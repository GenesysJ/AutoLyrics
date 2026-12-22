import wave

from mutagen import File as MutagenFile

from lyric_batcher.audio import (
    parse_lrc_timestamps,
    read_existing_lyrics,
    write_lyrics,
)


def test_parse_lrc_timestamps_converts_to_milliseconds() -> None:
    lyrics = "[00:01.25]First line\n[00:02.5][00:03.00]Second line"
    assert parse_lrc_timestamps(lyrics) == [
        ("First line", 1250),
        ("Second line", 2500),
        ("Second line", 3000),
    ]


def test_parse_lrc_timestamps_ignores_metadata_lines() -> None:
    assert parse_lrc_timestamps("[ar:Artist]\n[ti:Title]\nUn-timed line") == []


def test_mp3_write_stores_native_synced_id3_frame(tmp_path) -> None:
    path = tmp_path / "sample.mp3"
    mpeg_frame = b"\xff\xfb\x90\x64" + (b"\x00" * 413)
    path.write_bytes(mpeg_frame * 4)

    lyrics = "[00:01.25]First line\n[00:02.50]Second line"
    write_lyrics(path, lyrics, synced=True)

    audio = MutagenFile(path, easy=False)
    assert audio is not None
    assert audio.tags is not None
    assert len(audio.tags.getall("SYLT")) == 1
    assert audio.tags.getall("SYLT")[0].text == [
        ("First line", 1250),
        ("Second line", 2500),
    ]
    assert read_existing_lyrics(path) == "First line\nSecond line"

    write_lyrics(path, "Replacement plain lyrics", synced=False)
    audio = MutagenFile(path, easy=False)
    assert audio is not None
    assert audio.tags is not None
    assert audio.tags.getall("SYLT") == []
    assert read_existing_lyrics(path) == "Replacement plain lyrics"


def test_wav_is_supported_and_keeps_id3_lyrics(tmp_path) -> None:
    path = tmp_path / "sample.wav"
    with wave.open(str(path), "wb") as audio:
        audio.setnchannels(1)
        audio.setsampwidth(2)
        audio.setframerate(8_000)
        audio.writeframes(b"\x00\x00" * 800)

    write_lyrics(path, "WAV lyrics")

    tagged_audio = MutagenFile(path, easy=False)
    assert tagged_audio is not None
    assert tagged_audio.tags is not None
    assert read_existing_lyrics(path) == "WAV lyrics"
