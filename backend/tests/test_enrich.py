from app.models import Song
from app.services.enrich import apply_audio, apply_llm, fallback_tags, llm_tag_batch, normalize_tag

from .conftest import ScriptedLLM


def test_apply_audio_and_llm_sources():
    s = Song(id="x", title="t", artist="a", moods=[], genres=[], subgenres=[], sources={}, tag_genres=["Hip-Hop"], api_tags=[])
    apply_audio(s, {"bpm": 92.0, "key": "C", "scale": "major", "energy": 0.4})
    assert s.camelot == "8B" and s.sources["bpm"] == "audio"
    apply_llm(s, {"moods": ["Chill", "chill", "warm"], "genres": ["Hip-Hop"], "vibe": "Late night.", "valence": 3})
    assert s.moods == ["chill", "warm"] and s.genres == ["hip hop"] and s.valence == 1.0 and s.sources["vibe_text"] == "llm"


def test_fallback_tags():
    s = Song(id="x", genres=[], sources={}, tag_genres=["Rock"], api_tags=["alt-rock"])
    fallback_tags(s)
    assert s.genres == ["rock", "alternative rock"]
    assert normalize_tag("RnB") == "r&b"


async def test_llm_tag_batch_retries_bad_json():
    songs = [Song(id="1", title="a", artist="b", tag_genres=[], api_tags=[], classifier={})]
    llm = ScriptedLLM(["oops not json", '```json\n{"songs":[{"id":"1","moods":["happy"]}]}\n```'])
    out = await llm_tag_batch(llm, None, songs)
    assert out["1"]["moods"] == ["happy"]
