"""
Network Agent — graph analysis of entities extracted from vault data.

Builds a graph from claim co-occurrences, computes centrality metrics,
identifies clusters, and ranks entities by suspiciousness.
Returns JSON compatible with standard graph visualization formats.
"""

from __future__ import annotations

import logging
import re
from collections import defaultdict
from pathlib import Path

from ..vault.writer import VaultWriter
from ..vault.notes import parse_note
from ..vault import naming
from .entity_resolve import clarification_candidates, object_links, resolve_aliases

logger = logging.getLogger(__name__)


def _entity_text(value: str) -> str:
    """Normalize an entity label for conservative fuzzy matching."""
    value = re.sub(r"^(person|phone|place|device|account)-", "", value.lower())
    value = re.sub(r"[^a-z0-9]+", " ", value)
    return re.sub(r"\s+", " ", value).strip()


def _infer_relation(claim_text: str, left: str, right: str, entity_meta: dict) -> str:
    """Label a pair only when both mentions frame the same explicit action."""
    text = _entity_text(claim_text or "")
    labels = [_entity_text(entity_meta[key].get("label", key)) for key in (left, right)]
    if not all(label and re.search(r"\b" + re.escape(label) + r"\b", text) for label in labels):
        return "mentioned_together"
    verbs = {"pushed": "assaulted", "hit": "assaulted", "attacked": "assaulted",
             "took": "took", "stole": "took", "picked up": "took",
             "carried": "carried", "carrying": "carried"}
    for verb, relation in verbs.items():
        pattern = (r"\b" + re.escape(labels[0]) + r"\b.{0,35}\b" + re.escape(verb) +
                   r"\b.{0,35}\b" + re.escape(labels[1]) + r"\b")
        reverse = (r"\b" + re.escape(labels[1]) + r"\b.{0,35}\b" + re.escape(verb) +
                   r"\b.{0,35}\b" + re.escape(labels[0]) + r"\b")
        if re.search(pattern, text) or re.search(reverse, text):
            return relation
    return "mentioned_together"


def _load_vault_data(case_id: str) -> tuple[list[dict], list[dict]]:
    """Load all claims and entity notes from the vault for a case."""
    writer = VaultWriter.get_writer()
    case_path = writer.root / case_id

    claims: list[dict] = []
    entities: list[dict] = []

    # Load claims
    claims_dir = case_path / "claims"
    if claims_dir.exists():
        for md_file in sorted(claims_dir.glob("*.md")):
            if md_file.name.startswith("."):
                continue
            try:
                text = md_file.read_text(encoding="utf-8")
                fm, _ = parse_note(text)
                if fm.get("type") == "claim":
                    claims.append(fm)
            except Exception:
                pass

    # Load entities
    entities_dir = case_path / "entities"
    if entities_dir.exists():
        for subdir in entities_dir.iterdir():
            if not subdir.is_dir():
                continue
            for md_file in sorted(subdir.glob("*.md")):
                if md_file.name.startswith("."):
                    continue
                try:
                    text = md_file.read_text(encoding="utf-8")
                    fm, _ = parse_note(text)
                    if fm.get("type") == "entity":
                        entities.append(fm)
                except Exception:
                    pass

    return claims, entities


def _load_flags(case_id: str) -> list[dict]:
    flags = []
    for path in sorted((VaultWriter.get_writer().root / case_id / "flags").glob("*.md")):
        try:
            flags.append(parse_note(path.read_text(encoding="utf-8"))[0])
        except Exception as exc:
            logger.warning("Could not read flag %s: %s", path.name, exc)
    return flags


def _build_graph(claims: list[dict], entities: list[dict]) -> tuple[dict, list, dict]:
    """
    Build a co-occurrence graph from vault data.

    Nodes = entities (people, accounts, phones, places, devices)
    Edges = co-occurrence in a claim (both entities appear in same claim)

    Returns:
        nodes: dict of {node_id: {id, label, type, claim_count, evidence_count}}
        edges: list of {source, target, weight, claims}
    """
    # Build entity metadata index. Claim/evidence IDs are sets so merges never double count.
    entity_meta: dict[str, dict] = {}
    claim_sets: dict[str, set] = {}
    evidence_sets: dict[str, set] = {}
    for ent in entities:
        key = ent.get("key", "")
        if key:
            entity_meta[key] = {
                "id": key,
                "label": "Unknown person" if key == "PERSON-UNKNOWN" else ent.get("name", key),
                "type": ent.get("entity_type", "unknown"),
            }
            claim_sets[key] = set(ent.get("claims", []))
            evidence_sets[key] = set(ent.get("evidence", []))

    dynamic_aliases, dropped = resolve_aliases(entity_meta, claims)
    for key in dropped:
        entity_meta.pop(key)
    for alias, canonical in dynamic_aliases.items():
        source = entity_meta.pop(alias)
        entity_meta[canonical].setdefault("aliases", []).append(source["label"])
        claim_sets[canonical] |= claim_sets.pop(alias)
        evidence_sets[canonical] |= evidence_sets.pop(alias)

    # Build co-occurrence edges from claims
    edge_weights: dict[tuple[str, str], int] = defaultdict(int)
    edge_claims: dict[tuple[str, str], list[str]] = defaultdict(list)
    edge_relations: dict[tuple[str, str], dict[str, int]] = defaultdict(lambda: defaultdict(int))

    for claim in claims:
        claim_entities = []
        for ent_key in claim.get("entities", []):
            canonical = dynamic_aliases.get(ent_key, ent_key)
            if canonical not in dropped and canonical not in claim_entities:
                claim_entities.append(canonical)
        claim_id = claim.get("claim_id", "")
        for role_item in claim.get("roles") or []:
            if not isinstance(role_item, dict):
                continue
            try:
                role_key = naming.entity_key("person", str(role_item.get("entity", "")))
            except ValueError:
                continue
            role_key = dynamic_aliases.get(role_key, role_key)
            if role_key in claim_entities and role_key in entity_meta:
                role = str(role_item.get("role") or "").strip()
                if role:
                    entity_meta[role_key].setdefault("role_evidence", []).append({
                        "role": role, "claim_id": claim_id,
                        "source_file_id": claim.get("source_file_id"),
                    })

        # Ensure all entities appear as nodes
        for ent_key in claim_entities:
            entity_meta.setdefault(ent_key, {"id": ent_key, "label": ent_key, "type": "unknown"})
            claim_sets.setdefault(ent_key, set()).add(claim_id)

        # Add edges for all pairs
        for i, e1 in enumerate(claim_entities):
            for e2 in claim_entities[i + 1:]:
                if e1 == e2:
                    continue
                key = (min(e1, e2), max(e1, e2))
                edge_weights[key] += 1
                edge_relations[key][_infer_relation(claim.get("text", ""), e1, e2, entity_meta)] += 1
                if claim_id:
                    edge_claims[key].append(claim_id)

    for key, meta in entity_meta.items():
        meta["claim_count"] = len(claim_sets.get(key, ()))
        meta["evidence_count"] = len(evidence_sets.get(key, ()))

    edges = [
        {
            "source": k[0],
            "target": k[1],
            "weight": w,
            "claims": edge_claims[k],
            "relation": max(
                (r for r in edge_relations[k] if r != "mentioned_together"),
                key=edge_relations[k].get,
                default="mentioned_together",
            ),
            "relation_counts": dict(edge_relations[k]),
            "evidence_level": (
                "explicit_relation"
                if any(r != "mentioned_together" for r in edge_relations[k])
                else "co_occurrence"
            ),
        }
        for k, w in edge_weights.items()
    ]

    # Possible but unproven matches are shown, never merged.
    for generic, specific, certain in object_links(entity_meta, claims):
        if certain:
            continue
        edges.append({
            "source": min(generic, specific), "target": max(generic, specific), "weight": 0,
            "claims": sorted(claim_sets.get(generic, ())), "relation": "possibly_same_object (unconfirmed)",
            "relation_counts": {}, "evidence_level": "uncertain",
        })

    return entity_meta, edges, dynamic_aliases


def _build_events(claims: list[dict], entity_meta: dict, aliases: dict[str, str]) -> list[dict]:
    """Expose source-backed claims as events without inventing actions."""
    events = []
    for claim in claims:
        text = str(claim.get("text") or "").strip()
        if not text:
            continue
        entity_ids = []
        for raw in claim.get("entities") or []:
            key = aliases.get(str(raw), str(raw))
            if key in entity_meta and key not in entity_ids:
                entity_ids.append(key)
        events.append({
            "id": claim.get("claim_id"),
            "type": claim.get("claim_type") or "statement",
            "text": text,
            "when": claim.get("when"),
            "source_file_id": claim.get("source_file_id"),
            "source_ref": claim.get("source_ref"),
            "entities": entity_ids,
        })
    return events


def _compute_degree_centrality(entity_meta: dict, edges: list) -> dict[str, int]:
    """Compute degree (number of direct connections) for each node."""
    degree: dict[str, int] = defaultdict(int)
    for edge in edges:
        if edge.get("evidence_level") == "uncertain":
            continue
        degree[edge["source"]] += 1
        degree[edge["target"]] += 1
    return dict(degree)


def _compute_suspiciousness(
    entity_meta: dict,
    degree: dict[str, int],
    edges: list,
) -> dict[str, float]:
    """
    Rank entities by suspiciousness score (0.0–1.0).

    Factors:
    - Degree centrality (normalized): 40%
    - Claim count (normalized): 40%
    - Evidence count (normalized): 20%
    """
    if not entity_meta:
        return {}

    max_degree = max(degree.values(), default=1) or 1
    max_claims = max(e.get("claim_count", 0) for e in entity_meta.values()) or 1
    max_evidence = max(e.get("evidence_count", 0) for e in entity_meta.values()) or 1

    scores: dict[str, float] = {}
    for node_id, meta in entity_meta.items():
        d_score = degree.get(node_id, 0) / max_degree
        c_score = meta.get("claim_count", 0) / max_claims
        e_score = meta.get("evidence_count", 0) / max_evidence
        scores[node_id] = round(0.4 * d_score + 0.4 * c_score + 0.2 * e_score, 3)

    return scores


def _find_clusters(entity_meta: dict, edges: list) -> dict[str, int]:
    """
    Simple union-find clustering.
    Returns {node_id: cluster_id}.
    """
    parent: dict[str, str] = {k: k for k in entity_meta}

    def find(x: str) -> str:
        while parent[x] != x:
            parent[x] = parent[parent[x]]
            x = parent[x]
        return x

    def union(a: str, b: str) -> None:
        ra, rb = find(a), find(b)
        if ra != rb:
            parent[ra] = rb

    for edge in edges:
        s, t = edge["source"], edge["target"]
        if s in parent and t in parent and edge.get("evidence_level") != "uncertain":
            union(s, t)

    # Assign numeric cluster IDs
    root_to_cluster: dict[str, int] = {}
    cluster_counter = 0
    result: dict[str, int] = {}
    for node_id in entity_meta:
        root = find(node_id)
        if root not in root_to_cluster:
            root_to_cluster[root] = cluster_counter
            cluster_counter += 1
        result[node_id] = root_to_cluster[root]

    return result


def _generate_leads(
    entity_meta: dict,
    suspiciousness: dict[str, float],
    degree: dict[str, int],
    top_n: int = 5,
    claims: list[dict] | None = None,
    flags: list[dict] | None = None,
) -> list[dict]:
    """Generate investigation lead suggestions for the top-N most suspicious entities."""
    ranked = sorted(suspiciousness.items(), key=lambda x: x[1], reverse=True)[:top_n]
    leads = []
    for node_id, score in ranked:
        meta = entity_meta.get(node_id, {})
        leads.append({
            "entity_id": node_id,
            "entity_label": meta.get("label", node_id),
            "entity_type": meta.get("type", "unknown"),
            "suspiciousness_score": score,
            "degree": degree.get(node_id, 0),
            "claim_count": meta.get("claim_count", 0),
            "suggestion": _lead_suggestion(node_id, meta, claims or [], flags or []),
        })
    return leads


def _lead_suggestion(node_id: str, meta: dict, claims: list[dict], flags: list[dict]) -> str:
    """What this case's claims say about the entity, and what to verify next."""
    etype = meta.get("type", "unknown")
    label = meta.get("label", node_id)
    mine = [c for c in claims if node_id in (c.get("entities") or [])]
    ids = {c.get("claim_id") for c in mine}
    cited = ", ".join(sorted(i for i in ids if i)[:6]) or "none"
    times = sorted({t for c in mine for t in re.findall(r"\b\d{1,2}:\d{2}\b", str(c.get("text") or ""))})
    window = f" between {times[0]} and {times[-1]}" if len(times) > 1 else (f" around {times[0]}" if times else "")

    parts = [f"Claims: {cited}."]
    disputed = [f"{f.get('claim_a')} vs {f.get('claim_b')}" for f in flags
                if f.get("skeptic_verdict") != "explained_away"
                and {f.get("claim_a"), f.get("claim_b")} & ids]
    if disputed:
        parts.append(f"Disputed: {'; '.join(disputed[:3])}.")
    if any(str(c.get("source_ref", "")).endswith(", badge assignment") for c in mine):
        parts.append("Badge assignment does not show who used the badge.")
    if any("cannot identify" in str(c.get("text") or "").lower() for c in mine):
        parts.append("The source says an identification could not be made.")

    if etype == "person":
        action = f"Get independent corroboration (CCTV or another witness) of {label}'s movements{window}."
    elif etype == "place":
        action = f"Ask for CCTV and entry records covering {label}{window}."
    elif etype == "device" and "badge" in label.lower():
        action = f"Establish who held {label}{window}; compare the raw access log with CCTV."
    elif etype == "device":
        action = f"Verify where {label} was{window} (stock record, photo, recovery search)."
    elif etype == "account":
        action = f"Request the statement and transaction history for {label}."
    elif etype == "phone":
        action = f"With lawful authority, request call records for {label}{window}."
    else:
        action = f"Verify the references to {label}."
    return " ".join(parts + ["Next: " + action])


async def run_network_analysis(case_id: str) -> dict:
    """
    Build the entity network graph for a case.

    Returns a dict with:
      - nodes: list of node objects
      - edges: list of edge objects
      - clusters: dict of {node_id: cluster_id}
      - suspiciousness: dict of {node_id: score}
      - investigation_leads: list of lead suggestions
      - summary: overall summary stats
    """
    claims, entities = _load_vault_data(case_id)

    entity_meta, edges, aliases = _build_graph(claims, entities)
    events = _build_events(claims, entity_meta, aliases)
    degree = _compute_degree_centrality(entity_meta, edges)
    suspiciousness = _compute_suspiciousness(entity_meta, degree, edges)
    clusters = _find_clusters(entity_meta, edges)
    canonical = [dict(c, entities=[aliases.get(e, e) for e in c.get("entities") or []]) for c in claims]
    leads = _generate_leads(entity_meta, suspiciousness, degree, claims=canonical, flags=_load_flags(case_id))

    # Build final node list with all computed properties
    nodes = []
    for node_id, meta in entity_meta.items():
        nodes.append({
            **meta,
            "degree": degree.get(node_id, 0),
            "suspiciousness": suspiciousness.get(node_id, 0.0),
            "cluster": clusters.get(node_id, 0),
        })

    # Sort nodes by suspiciousness descending
    nodes.sort(key=lambda n: n["suspiciousness"], reverse=True)

    num_clusters = len(set(clusters.values())) if clusters else 0

    return {
        "case_id": case_id,
        "nodes": nodes,
        "edges": edges,
        "entity_clarifications": clarification_candidates(entity_meta, canonical),
        "events": events,
        "clusters": clusters,
        "suspiciousness": suspiciousness,
        "investigation_leads": leads,
        "summary": {
            "total_entities": len(nodes),
            "total_edges": len(edges),
            "total_clusters": num_clusters,
            "total_claims": len(claims),
            "top_entity": nodes[0]["label"] if nodes else None,
        },
    }
