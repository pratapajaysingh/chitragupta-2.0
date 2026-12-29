from app.agents.network import _restore_mentions
from app.agents.contradiction import _detect_conflicts


def test_unseen_witness_subject_and_scope():
    people = [{"key": "PERSON-ira-das", "name": "Ira Das", "entity_type": "person"},
              {"key": "PLACE-security-desk", "name": "security desk", "entity_type": "place"}]
    claims = [
        dict(claim_id="X", text="I saw Ira pass security with a parcel at about 09:42.",
             entities=["PERSON-jo"], when="09:42"),
        dict(claim_id="Y", text="I saw Ira Das pass the security desk without any parcel at 09:42.",
             entities=["PERSON-kim"], when="09:42")]
    _restore_mentions(claims, people)
    assert _detect_conflicts(claims, 15)[0]["conflict_type"] == "possession"
    claims[1]["when"] = "10:30"
    claims[1]["text"] = claims[1]["text"].replace("09:42", "10:30")
    assert not _detect_conflicts(claims, 15)


def test_movement_and_schedule():
    claims = [dict(claim_id=str(i), text=text, when="08:12", entities=["PERSON-nia"])
              for i, text in enumerate(["Nia entered the hall.", "Nia did not enter the hall."])]
    assert _detect_conflicts(claims, 15)[0]["conflict_type"] == "movement"
    claims[0]["text"] = "Nia was scheduled to enter the hall."
    assert not _detect_conflicts(claims, 15)
