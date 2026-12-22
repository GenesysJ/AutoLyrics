import wave

from mutagen import File as MutagenFile

from autolyrics.audio import (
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


def test_legacy_id3_lyrics_are_normalized_without_changing_content(tmp_path) -> None:
    from mutagen.id3 import ID3, SYLT, USLT
    from mutagen.mp3 import MP3

    from autolyrics.audio import (
        normalize_existing_lyrics,
        read_existing_synced_lyrics,
        verify_lyrics_write,
    )

    path = tmp_path / "legacy.mp3"
    path.write_bytes((b"\xff\xfb\x90\x64" + (b"\x00" * 413)) * 4)
    audio = MP3(path)
    if audio.tags is None:
        audio.add_tags()
    audio.tags.add(
        USLT(encoding=3, lang="und", desc="Legacy application", text="Ligne une\nLigne deux")
    )
    audio.tags.add(
        SYLT(
            encoding=3,
            lang="und",
            format=2,
            type=1,
            desc="Legacy application",
            text=[("Ligne une", 1000), ("Ligne deux", 2500)],
        )
    )
    audio.save(v2_version=3)

    before_plain = read_existing_lyrics(path)
    before_synced = read_existing_synced_lyrics(path)
    changed, tag_name = normalize_existing_lyrics(path)

    assert changed is True
    assert tag_name == "ID3 USLT + SYLT"
    normalized = ID3(path)
    assert normalized.getall("USLT")[0].desc == ""
    assert normalized.getall("USLT")[0].lang == "eng"
    assert normalized.getall("SYLT")[0].desc == ""
    assert normalized.getall("SYLT")[0].lang == "eng"
    assert read_existing_lyrics(path) == before_plain
    assert read_existing_synced_lyrics(path) == before_synced
    assert verify_lyrics_write(path, before_plain)
    assert verify_lyrics_write(
        path,
        before_plain,
        expected_synced_lyrics=before_synced,
    )


def test_lrc_metadata_directives_are_not_embedded_in_plain_lyrics(tmp_path) -> None:
    from autolyrics.audio import _plain_text_from_lrc

    assert (
        _plain_text_from_lrc("[ar:Artist]\n[ti:Title]\n[00:01.00]First line\n[00:02.00]Second line")
        == "First line\nSecond line"
    )
