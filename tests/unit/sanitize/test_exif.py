"""SAN-001.2: lossless metadata strip and read-back (SAN-001.D3, D4, D11–D15).

Synthetic images only, generated here and seeded with made-up tag values through exiftool.
"""

import logging
import re
import shutil
import struct
import subprocess
import traceback
import zlib
from pathlib import Path

import pytest
from PIL import Image, ImageCms, PngImagePlugin
from pillow_heif import register_heif_opener

from classifier.db.models import SanitizeLog
from classifier.sanitize import exif
from classifier.sanitize.exif import (
    RESIDUAL_REASON,
    STRIP_ALL_RULE_ID,
    UNAVAILABLE_REASON,
    MetadataStripError,
    MetadataUnavailableError,
    Tag,
    Tags,
    log_field,
    read_tags,
    strip_metadata,
)
from classifier.sanitize.rules import (
    LOG_KEY_ENV,
    ExifFieldRule,
    ExifSettings,
    Rules,
    before_hash,
    log_key,
)

register_heif_opener()

KEY = log_key({LOG_KEY_ENV: "00112233445566778899aabbccddeeff"})


def db_field_check() -> re.Pattern[str]:
    """The exif pattern of DB-002.D1's sanitize_log.field check, read from the model."""
    (check,) = (c for c in SanitizeLog.__table__.constraints if c.name == "sanitize_log_field")
    (pattern,) = re.findall(r"field ~ '([^']+)'", str(check.sqltext))
    return re.compile(pattern)


DB_FIELD_CHECK = db_field_check()  # SAN-001.D14 must fit it


def test_the_db_field_check_is_the_exif_pattern() -> None:
    assert DB_FIELD_CHECK.pattern.startswith("^exif:")
    assert DB_FIELD_CHECK.fullmatch("exif:EXIF:GPSLatitude")
    assert not DB_FIELD_CHECK.fullmatch("exif:EXIF:Zyxwq Plonk")


# Made-up values that must never surface anywhere but a hash.
SECRETS = {
    "Artist": "Zyxwq Plonk Artist",
    "Software": "Zyxwq Plonk Software",
    "Copyright": "Zyxwq Plonk Copyright",
    "ImageDescription": "Zyxwq Plonk Description",
    "SerialNumber": "ZYXWQ-SERIAL-4242",
    "XMP-dc:Creator": "Zyxwq Plonk Creator",
    "IPTC:By-line": "Zyxwq Plonk Byline",
    "Comment": "Zyxwq Plonk Comment",
}
OPTION_LIKE = "-delete_original!"  # a value that reads as an exiftool option
GPS = ("-GPSLatitude=12.3456", "-GPSLatitudeRef=N", "-GPSLongitude=65.4321", "-GPSLongitudeRef=W")
KEEP_SEED = ("-Orientation#=6", "-DateTimeOriginal=2020:01:02 03:04:05")
NEVER_SURVIVES = {"Artist", "Software", "Copyright", "ImageDescription", "SerialNumber",
                  "Creator", "By-line", "Comment", "GPSLatitude", "GPSLongitude"}  # fmt: skip

FORMATS = {"jpg": "JPEG", "png": "PNG", "webp": "WEBP", "gif": "GIF", "tif": "TIFF", "heic": "HEIF"}
SRGB = ImageCms.ImageCmsProfile(ImageCms.createProfile("sRGB")).tobytes()


def rules(keep: list[str] | None = None, drops: tuple[ExifFieldRule, ...] = ()) -> Rules:
    if keep is None:
        keep = ["Orientation", "DateTimeOriginal"]
    return Rules(exif=ExifSettings(mode="strip_all", keep=keep), rules=drops, log_key=KEY)


def picture() -> Image.Image:
    image = Image.new("RGB", (24, 16), (10, 200, 30))
    for x in range(24):
        image.putpixel((x, 5), (x * 10, 0, 255))
        image.putpixel((x, 9), (255, x * 10, 0))
    return image


def make_image(path: Path, fmt: str) -> Path:
    image = picture()
    options: dict[str, object] = {}
    if fmt != "GIF":
        options["icc_profile"] = SRGB
    if fmt == "WEBP":
        options["lossless"] = True
    (image.convert("P") if fmt == "GIF" else image).save(path, fmt, **options)
    return path


def seed(path: Path, *extra: str) -> None:
    values = [f"-{tag}={value}" for tag, value in SECRETS.items()]
    done = subprocess.run(
        ["exiftool", "-m", "-q", "-q", "-overwrite_original", *values, *GPS, *KEEP_SEED,
         *extra, str(path)],
        capture_output=True,
        check=False,
    )  # fmt: skip
    assert done.returncode == 0, "seeding the synthetic image failed"


def seeded(tmp_path: Path, ext: str) -> Path:
    path = make_image(tmp_path / f"work image.{ext}", FORMATS[ext])
    seed(path)
    return path


def pixels(path: Path) -> tuple[str, tuple[int, int], bytes]:
    with Image.open(path) as image:
        return image.mode, image.size, image.tobytes()


def icc(path: Path) -> bytes:
    return subprocess.run(
        ["exiftool", "-b", "-ICC_Profile", str(path)], capture_output=True, check=True
    ).stdout


def names(tags: Tags) -> set[str]:
    return {tag.name for tag in tags.entries}


def surfaces(*objects: object) -> str:
    return "\n".join(f"{obj!r}\n{obj!s}" for obj in objects)


def assert_clean(text: str) -> None:
    for secret in (*SECRETS.values(), "12.3456", "65.4321"):
        assert secret not in text


def spy_on_exiftool(monkeypatch: pytest.MonkeyPatch) -> list[list[str]]:
    calls: list[list[str]] = []
    real = exif._exiftool

    def spy(args: list[str]) -> subprocess.CompletedProcess[bytes] | None:
        calls.append(args)
        return real(args)

    monkeypatch.setattr(exif, "_exiftool", spy)
    return calls


# --- read_tags ---------------------------------------------------------------------------


def test_read_tags_sees_seeded_tags_and_skips_file_system_groups(tmp_path: Path) -> None:
    tags = read_tags(seeded(tmp_path, "jpg"))
    assert tags.file_type == "JPEG"
    assert {"Artist", "GPSLatitude", "Creator", "By-line", "Orientation"} <= names(tags)
    assert not {"FileName", "Directory", "ExifToolVersion"} & names(tags)
    groups = {(tag.group0, tag.group1) for tag in tags.entries}
    assert ("EXIF", "GPS") in groups and ("XMP", "XMP-dc") in groups


def test_tags_repr_shows_no_name_or_value(tmp_path: Path) -> None:
    tags = read_tags(seeded(tmp_path, "jpg"))
    text = surfaces(tags, *tags.entries)
    assert_clean(text)
    assert "Artist" not in text and "GPSLatitude" not in text
    assert re.fullmatch(r"Tags\(file_type='JPEG', count=\d+\)", repr(tags))


@pytest.mark.parametrize(
    "stdout",
    [
        b'[{"SourceFile": "/w", "ExifTool:Error": "Zyxwq Plonk Artist", "IFD0:Artist": "x"}]',
        b"Zyxwq Plonk Artist: not json",
        b"[]",
        b'{"IFD0:Artist": "Zyxwq Plonk Artist"}',
    ],
)
def test_read_tags_fails_closed_on_an_error_or_unparseable_output(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, stdout: bytes
) -> None:
    path = make_image(tmp_path / "work.jpg", "JPEG")
    monkeypatch.setattr(
        exif, "_exiftool", lambda args: subprocess.CompletedProcess(args, 0, stdout, b"")
    )
    with pytest.raises(MetadataStripError) as caught:
        read_tags(path)
    assert caught.value.__cause__ is None and caught.value.__context__ is None
    assert_clean(str(caught.value) + repr(caught.value))


def test_strip_fails_closed_on_a_non_image(tmp_path: Path) -> None:
    path = tmp_path / "text.jpg"  # exiftool reads it as TXT, and can't write it
    path.write_bytes(b"not an image " + SECRETS["Artist"].encode())
    with pytest.raises(MetadataStripError) as caught:
        strip_metadata(path, rules())
    assert caught.value.__cause__ is None and caught.value.__context__ is None
    assert_clean(str(caught.value))


# --- log_field (SAN-001.D14, DB-002.D1) ----------------------------------------------------


@pytest.mark.parametrize(
    ("tag", "expected"),
    [
        (Tag("EXIF", "GPS", "GPSLatitude", "x"), "exif:EXIF:GPSLatitude"),
        (Tag("XMP", "XMP-dc", "Creator", "x"), "exif:XMP:Creator"),
        (Tag("IPTC", "IPTC", "By-line", "x"), "exif:IPTC:By-line"),
        (Tag("PNG", "PNG", "ZyxwqPlonkKeyword", "x"), "exif:PNG:unknown"),
        (Tag("EXIF", "IFD0", "Zyxwq Plonk", "x"), "exif:EXIF:unknown"),
        (Tag("Zyxwq Plonk", "Zyxwq Plonk", "Artist", "x"), "exif:unknown"),
        (Tag("EXIF", "IFD0", "Artist" + "x" * 80, "x"), "exif:EXIF:unknown"),
    ],
)
def test_log_field_names_only_tags_exiftool_knows(tag: Tag, expected: str) -> None:
    assert log_field(tag) == expected
    assert DB_FIELD_CHECK.fullmatch(log_field(tag))


# --- strip_metadata, per format -------------------------------------------------------------


@pytest.mark.parametrize("ext", sorted(FORMATS))
def test_strip_keeps_only_the_keep_list_icc_and_structure(tmp_path: Path, ext: str) -> None:
    path = seeded(tmp_path, ext)
    before = read_tags(path)
    original_pixels = pixels(path)
    original_icc = icc(path)

    redactions = strip_metadata(path, rules())

    after = read_tags(path)
    assert not NEVER_SURVIVES & names(after)
    assert {"Orientation", "DateTimeOriginal"} <= names(after)
    assert all(exif._allowed(tag, rules()) for tag in after.entries)
    assert pixels(path) == original_pixels
    assert icc(path) == original_icc
    if ext != "gif":
        assert original_icc  # the profile is really there, and kept (SAN-001.D4)

    assert redactions
    assert all(row.rule_id == STRIP_ALL_RULE_ID for row in redactions)
    assert all(row.after_value is None for row in redactions)
    assert all(DB_FIELD_CHECK.fullmatch(row.field) for row in redactions)
    hashes = {row.before_hash for row in redactions}
    assert before_hash(SECRETS["XMP-dc:Creator"], KEY) in hashes
    seeded_values = {t.value for t in before.entries if t.name in NEVER_SURVIVES}
    assert seeded_values
    assert {before_hash(value, KEY) for value in seeded_values} <= hashes
    assert_clean(surfaces(redactions, *(row.field for row in redactions)))


def test_tiff_ifd0_leftovers_are_removed_by_the_second_pass(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    path = seeded(tmp_path, "tif")
    calls = spy_on_exiftool(monkeypatch)
    strip_metadata(path, rules())
    targeted = {arg for args in calls for arg in args if arg.startswith("-IFD0:")}
    assert "-IFD0:Artist=" in targeted
    assert not {"-IFD0:ImageWidth=", "-IFD0:StripOffsets="} & targeted
    assert not {"Artist", "Software"} & names(read_tags(path))


def test_bmp_is_left_as_is_and_checked_by_read_back(tmp_path: Path) -> None:
    path = tmp_path / "plain.bmp"
    picture().save(path, "BMP")
    data = path.read_bytes()
    assert strip_metadata(path, rules()) == []
    assert path.read_bytes() == data


def test_a_second_strip_is_a_no_op(tmp_path: Path) -> None:
    path = seeded(tmp_path, "jpg")
    strip_metadata(path, rules())
    first = pixels(path), read_tags(path).entries
    assert strip_metadata(path, rules()) == []
    assert (pixels(path), read_tags(path).entries) == first


def test_adobe_app14_is_kept_in_a_cmyk_jpeg(tmp_path: Path) -> None:
    path = tmp_path / "cmyk.jpg"
    picture().convert("CMYK").save(path, "JPEG", quality=95)
    seed(path)
    original = pixels(path)
    adobe = {t for t in read_tags(path).entries if t.group1 == "Adobe"}
    assert adobe  # Pillow writes APP14 for CMYK

    strip_metadata(path, rules())

    assert {t for t in read_tags(path).entries if t.group1 == "Adobe"} == adobe  # D13
    assert pixels(path) == original


def test_jfif_is_removed(tmp_path: Path) -> None:
    path = seeded(tmp_path, "jpg")
    assert any(t.group0 == "JFIF" for t in read_tags(path).entries)
    strip_metadata(path, rules())
    assert not any(t.group0 == "JFIF" for t in read_tags(path).entries)


def test_an_empty_keep_list_keeps_nothing_but_structure(tmp_path: Path) -> None:
    path = seeded(tmp_path, "png")
    strip_metadata(path, rules(keep=[]))
    assert not {"Orientation", "DateTimeOriginal"} & names(read_tags(path))


# --- exif_field rules (SAN-001.D11, D12, D15) -----------------------------------------------


def test_exif_field_beats_the_keep_list(tmp_path: Path) -> None:
    path = seeded(tmp_path, "jpg")
    drop = ExifFieldRule(id="no-orientation", type="exif_field", fields=["Orientation"])
    redactions = strip_metadata(path, rules(drops=(drop,)))
    assert "Orientation" not in names(read_tags(path))
    assert "DateTimeOriginal" in names(read_tags(path))
    rows = [row for row in redactions if row.field == "exif:EXIF:Orientation"]
    assert [row.rule_id for row in rows] == ["no-orientation"]


def test_exif_field_takes_its_own_rule_id_for_a_tag_outside_the_keep_list(
    tmp_path: Path,
) -> None:
    path = seeded(tmp_path, "jpg")
    drop = ExifFieldRule(id="no-gps", type="exif_field", fields=["GPS:GPSLatitude"])
    redactions = strip_metadata(path, rules(drops=(drop,)))
    by_field = {row.field: row.rule_id for row in redactions}
    assert by_field["exif:EXIF:GPSLatitude"] == "no-gps"
    assert by_field["exif:EXIF:GPSLongitude"] == STRIP_ALL_RULE_ID
    assert by_field["exif:EXIF:Artist"] == STRIP_ALL_RULE_ID


def test_exif_field_never_removes_a_structure_or_icc_tag(tmp_path: Path) -> None:
    path = make_image(tmp_path / "work.tif", "TIFF")
    original = pixels(path), icc(path)
    drop = ExifFieldRule(
        id="too-far", type="exif_field", fields=["ImageWidth", "StripOffsets", "ProfileDescription"]
    )
    strip_metadata(path, rules(drops=(drop,)))
    assert (pixels(path), icc(path)) == original
    assert {"ImageWidth", "StripOffsets", "ProfileDescription"} <= names(read_tags(path))


# --- the public allow-list for gate 2 (SAN-001.4.1) ------------------------------------------


@pytest.mark.parametrize(
    ("group0", "group1", "tag"),
    [
        ("ICC_Profile", "ICC-header", "ProfileDescription"),  # D4: any tag of the ICC group
        ("ICC_Profile", "ICC_Profile", "MadeUpTag"),
        ("APP14", "Adobe", "ColorTransform"),  # D13: any tag of the APP14 group
        ("APP14", "Adobe", "DCTEncodeVersion"),
        ("File", "File", "ImageWidth"),
        ("EXIF", "IFD0", "StripOffsets"),  # D15: a TIFF structure tag
        ("PNG", "PNG", "BitDepth"),
        ("RIFF", "RIFF", "VP8Version"),
        ("QuickTime", "QuickTime", "ImageSpatialExtent"),
        ("PNG", "PNG-cICP", "ColorPrimaries"),  # SAN-012.1
        ("PNG", "PNG-cICP", "TransferCharacteristics"),
        ("PNG", "PNG-cICP", "MatrixCoefficients"),
        ("PNG", "PNG-cICP", "VideoFullRangeFlag"),
        ("GIF", "GIF", "PixelAspectRatio"),
    ],
)
def test_is_structure_tag_keeps_icc_app14_and_structure(group0: str, group1: str, tag: str) -> None:
    assert exif.is_structure_tag(Tag(group0, group1, tag, "1"))


@pytest.mark.parametrize(
    ("group0", "group1", "tag"),
    [
        ("EXIF", "IFD0", "Artist"),
        ("EXIF", "GPS", "GPSLatitude"),
        ("EXIF", "IFD0", "Orientation"),  # kept by the keep list, not by structure
        ("EXIF", "ExifIFD", "DateTimeOriginal"),
        ("XMP", "XMP-dc", "Creator"),
        ("IPTC", "IPTC", "By-line"),
        ("JFIF", "JFIF", "JFIFVersion"),  # D13: JFIF is removed
        ("EXIF", "GPS", "ImageWidth"),  # a structure name under the wrong group
        ("PNG", "PNG", "StripOffsets"),
        ("PNG", "PNG-cICP", "MadeUpTag"),  # SAN-012.1: only the listed names
        ("GIF", "GIF", "MadeUpTag"),
        ("PNG", "PNG", "ColorPrimaries"),  # a cICP name under the wrong group
        ("GIF", "GIF", "ColorPrimaries"),
    ],
)
def test_is_structure_tag_refuses_metadata_and_wrong_groups(
    group0: str, group1: str, tag: str
) -> None:
    assert not exif.is_structure_tag(Tag(group0, group1, tag, "1"))


@pytest.mark.parametrize("ext", sorted(FORMATS))
def test_is_structure_tag_agrees_with_the_strip(tmp_path: Path, ext: str) -> None:
    path = seeded(tmp_path, ext)
    before = read_tags(path)
    strip_metadata(path, rules(keep=[]))
    after = read_tags(path)
    # With an empty keep list, everything that survives is a structure tag, and none of
    # the seeded metadata counts as one.
    assert after.entries
    assert all(exif.is_structure_tag(t) for t in after.entries)
    assert all(exif.is_allowed(t, rules(keep=[])) for t in after.entries)
    assert not any(exif.is_structure_tag(t) for t in before.entries if t.name in NEVER_SURVIVES)


def test_is_allowed_follows_the_keep_list_and_exif_field_rules() -> None:
    orientation = Tag("EXIF", "IFD0", "Orientation", "6")
    artist = Tag("EXIF", "IFD0", "Artist", SECRETS["Artist"])
    width = Tag("EXIF", "IFD0", "ImageWidth", "24")
    drop = ExifFieldRule(id="drops", type="exif_field", fields=["Orientation", "ImageWidth"])
    assert exif.is_allowed(orientation, rules())
    assert not exif.is_allowed(artist, rules())
    assert not exif.is_allowed(orientation, rules(drops=(drop,)))  # D15: beats the keep list
    assert exif.is_allowed(width, rules(drops=(drop,)))  # D15: never a structure tag


# --- PNG cICP and GIF pixel aspect (SAN-012.1) -----------------------------------------------


def png_with_cicp(path: Path) -> Path:
    """A synthetic PNG with a cICP chunk (BT.709 primaries, sRGB transfer, RGB, full range)."""
    make_image(path, "PNG")
    data = path.read_bytes()
    body = b"cICP" + bytes([1, 13, 0, 1])
    chunk = struct.pack(">I", 4) + body + struct.pack(">I", zlib.crc32(body))
    ihdr_end = 8 + 4 + 4 + 13 + 4  # signature, then IHDR's length, type, data and CRC
    path.write_bytes(data[:ihdr_end] + chunk + data[ihdr_end:])
    return path


def gif_with_pixel_aspect(path: Path) -> Path:
    """A synthetic GIF whose logical screen descriptor sets a pixel aspect ratio."""
    make_image(path, "GIF")
    data = bytearray(path.read_bytes())
    data[12] = 33  # (33 + 15) / 64 = 0.75
    path.write_bytes(bytes(data))
    return path


STRUCTURE_CASES = {
    "png-cicp": (png_with_cicp, "PNG-cICP", "VideoFullRangeFlag"),
    "gif-aspect": (gif_with_pixel_aspect, "GIF", "PixelAspectRatio"),
}


@pytest.mark.parametrize("case", sorted(STRUCTURE_CASES))
def test_cicp_and_gif_pixel_aspect_pass_the_read_back(tmp_path: Path, case: str) -> None:
    build, group, name = STRUCTURE_CASES[case]
    path = build(tmp_path / f"work image.{case.split('-')[0]}")
    seed(path)
    strip_metadata(path, rules(keep=[]))
    after = read_tags(path)
    assert any(t.group1 == group and t.name == name for t in after.entries)
    assert all(exif.is_structure_tag(t) for t in after.entries)


@pytest.mark.parametrize("case", sorted(STRUCTURE_CASES))
def test_an_unlisted_tag_in_those_groups_still_fails_closed(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, case: str
) -> None:
    build, group, name = STRUCTURE_CASES[case]
    path = build(tmp_path / f"work image.{case.split('-')[0]}")
    # The same file, with one of its real tags left off the allow-list: the group allows
    # only the names it lists, so the read-back refuses it (SAN-001.D2).
    monkeypatch.setitem(exif._STRUCTURE_TAGS, group, exif._STRUCTURE_TAGS[group] - {name})
    with pytest.raises(MetadataStripError) as caught:
        strip_metadata(path, rules(keep=[]))
    assert caught.value.reason == RESIDUAL_REASON
    assert name not in str(caught.value) and group not in str(caught.value)


# --- fail closed (SAN-001.D2)----------------------------------------------------------------


def test_a_residual_tag_fails_closed(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    path = seeded(tmp_path, "jpg")
    monkeypatch.setattr(exif, "_write", lambda args, file: None)  # the strip does nothing
    with pytest.raises(MetadataStripError) as caught:
        strip_metadata(path, rules())
    error = caught.value
    assert error.reason == RESIDUAL_REASON == "sanitize_metadata_residual"
    assert error.__cause__ is None and error.__context__ is None
    assert_clean(str(error))
    assert "Artist" not in str(error) and "GPS" not in str(error)


def test_a_failing_exiftool_fails_closed_without_its_output(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    path = seeded(tmp_path, "jpg")
    leak = SECRETS["Artist"].encode()
    real = exif._exiftool

    def failing(args: list[str]) -> subprocess.CompletedProcess[bytes] | None:
        if "-overwrite_original" in args:
            return subprocess.CompletedProcess(args, 1, stdout=leak, stderr=leak)
        return real(args)

    monkeypatch.setattr(exif, "_exiftool", failing)
    with pytest.raises(MetadataStripError) as caught:
        strip_metadata(path, rules())
    assert caught.value.__cause__ is None and caught.value.__context__ is None
    assert_clean(str(caught.value) + repr(caught.value))


@pytest.mark.parametrize("trouble", ["missing", "timeout"])
def test_a_missing_or_hung_exiftool_fails_closed(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, trouble: str
) -> None:
    path = make_image(tmp_path / "work.jpg", "JPEG")

    def run(*args: object, **kwargs: object) -> object:
        if trouble == "missing":
            raise FileNotFoundError(2, "no such file", SECRETS["Artist"])
        raise subprocess.TimeoutExpired(cmd=[SECRETS["Artist"]], timeout=1)

    monkeypatch.setattr(exif.subprocess, "run", run)
    with pytest.raises(MetadataStripError) as caught:
        strip_metadata(path, rules())
    assert caught.value.__cause__ is None and caught.value.__context__ is None
    assert_clean(str(caught.value))


def test_a_missing_working_copy_fails_closed(tmp_path: Path) -> None:
    with pytest.raises(MetadataStripError) as caught:
        strip_metadata(tmp_path / "absent.jpg", rules())
    assert caught.value.__context__ is None


@pytest.mark.parametrize("method", ["is_file", "resolve", "is_symlink"])
def test_an_os_error_on_the_working_copy_fails_closed_without_the_path(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, method: str
) -> None:
    # Regression (PR #73 round 1): an OSError's message holds the path.
    path = make_image(tmp_path / f"{SECRETS['Artist']}.jpg", "JPEG")

    def denied(self: Path, *args: object, **kwargs: object) -> object:
        raise PermissionError(13, "Permission denied", str(self))

    monkeypatch.setattr(Path, method, denied)
    for call in (read_tags, lambda p: strip_metadata(p, rules())):
        with pytest.raises(MetadataStripError) as caught:
            call(path)
        assert caught.value.__cause__ is None and caught.value.__context__ is None
        assert_clean(str(caught.value) + repr(caught.value))
        assert str(tmp_path) not in str(caught.value)


def test_a_symlinked_working_copy_is_refused(tmp_path: Path) -> None:
    target = seeded(tmp_path, "jpg")
    data = target.read_bytes()
    link = tmp_path / "link.jpg"
    link.symlink_to(target)
    with pytest.raises(MetadataStripError) as caught:
        strip_metadata(link, rules())
    assert "symbolic link" in str(caught.value)
    assert str(tmp_path) not in str(caught.value)
    assert caught.value.__cause__ is None and caught.value.__context__ is None
    assert target.read_bytes() == data


@pytest.mark.parametrize(
    "stdout",
    [
        # Regression (PR #73 round 1): a key with more than three parts was skipped.
        b'[{"SourceFile": "/w", "File:FileType": "JPEG", "XMP:XMP-dc:Creator:x": "Zyxwq"}]',
        b'[{"SourceFile": "/w", "File:FileType": "JPEG", "EXIF::Artist": "Zyxwq"}]',
        b'[{"SourceFile": "/w", "File:FileType": "JPEG", "Artist": "Zyxwq"}]',
        # Well-formed JSON of an unexpected shape.
        b"[[1, 2]]",
        b'[[["File:FileType", "JPEG"], [1, 2]]]',
        b"[{}]",
        b'[{"SourceFile": "/w"}]',
    ],
)
def test_read_tags_fails_closed_on_keys_or_json_it_cannot_account_for(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, stdout: bytes
) -> None:
    path = make_image(tmp_path / "work.jpg", "JPEG")
    monkeypatch.setattr(
        exif, "_exiftool", lambda args: subprocess.CompletedProcess(args, 0, stdout, b"")
    )
    with pytest.raises(MetadataStripError) as caught:
        read_tags(path)
    assert caught.value.__cause__ is None and caught.value.__context__ is None
    assert "Zyxwq" not in str(caught.value) + repr(caught.value)


def test_known_tags_are_the_listed_names_only() -> None:
    listing = (
        "Available tags:\n  Artist Comment\n\n  GPSLatitude\nCommand-line shortcuts:\n  AllDates\n"
    )
    assert exif._tag_names(listing) == {"Artist", "Comment", "GPSLatitude"}
    known = exif._known_tags()
    assert "Artist" in known and "GPSLatitude" in known
    assert not {"Available", "tags", "Command-line", "shortcuts", "AllDates"} & known
    assert log_field(Tag("PNG", "PNG", "Available", "x")) == "exif:PNG:unknown"


# --- arguments and privacy ------------------------------------------------------------------


def test_option_like_values_and_paths_never_become_exiftool_options(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.chdir(tmp_path)
    path = make_image(tmp_path / "-ver", "JPEG")  # a relative `-ver` would print a version
    seed(path, f"-Artist={OPTION_LIKE}", "-XMP-dc:Creator=-all=", "-Comment=-@ /etc/passwd")
    original = pixels(path)
    calls = spy_on_exiftool(monkeypatch)

    redactions = strip_metadata(Path("-ver"), rules())

    assert not {"Artist", "Creator", "Comment"} & names(read_tags(path))
    assert pixels(path) == original
    assert before_hash(OPTION_LIKE, KEY) in {row.before_hash for row in redactions}
    for args in calls:
        if args != ["-list"]:
            assert args[-1].startswith("/")  # the path is absolute, never an option
        assert not any(OPTION_LIKE in arg or "/etc/passwd" in arg for arg in args)


def test_planted_secrets_appear_nowhere(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    caplog.set_level(logging.DEBUG)
    keyword = "ZyxwqPlonkKeyword"
    path = tmp_path / "work.png"
    info = PngImagePlugin.PngInfo()
    info.add_text(keyword, SECRETS["Comment"])
    picture().save(path, "PNG", pnginfo=info, icc_profile=SRGB)
    seed(path)
    tags = read_tags(path)
    assert keyword in names(tags)

    redactions = strip_metadata(path, rules())

    assert "exif:PNG:unknown" in {row.field for row in redactions}  # SAN-001.D14
    text = surfaces(tags, *tags.entries, redactions, *redactions, *(r.field for r in redactions))
    assert_clean(text)
    assert keyword not in text
    assert all(DB_FIELD_CHECK.fullmatch(row.field) for row in redactions)

    # And through the failure path: the residual's message names neither.
    info = PngImagePlugin.PngInfo()
    info.add_text(keyword, SECRETS["Comment"])
    picture().save(path, "PNG", pnginfo=info, icc_profile=SRGB)
    seed(path)
    monkeypatch.setattr(exif, "_write", lambda args, file: None)
    with pytest.raises(MetadataStripError) as caught:
        strip_metadata(path, rules())
    assert_clean(str(caught.value) + repr(caught.value))
    assert keyword not in str(caught.value) + repr(caught.value)
    assert_clean(caplog.text)
    assert keyword not in caplog.text


def test_a_value_with_a_lone_surrogate_is_hashed_not_refused() -> None:
    # exiftool's output is decoded with surrogateescape, so a byte that isn't UTF-8
    # arrives as a lone surrogate; before_hash takes it with surrogatepass.
    value = b"Zyxwq\xff".decode("utf-8", "surrogateescape")
    tag = Tag("EXIF", "IFD0", "Artist", value)
    rows = exif._redactions(Tags("JPEG", (tag,)), Tags("JPEG", ()), rules())
    assert [row.field for row in rows] == ["exif:EXIF:Artist"]
    assert rows[0].before_hash == before_hash(value, KEY)


def test_working_copy_with_spaces_and_non_ascii_name(tmp_path: Path) -> None:
    folder = tmp_path / "dossier été"
    folder.mkdir()
    path = seeded(tmp_path, "webp")
    target = Path(shutil.move(path, folder / "copie çà.webp"))
    strip_metadata(target, rules())
    assert not NEVER_SURVIVES & names(read_tags(target))


# --- unavailable vs residual (SAN-003.D1) -----------------------------------------------

PLANT = "Zyxwq-Plonk-Planted"  # a made-up name that must reach no message, log or chain


def assert_unavailable(error: MetadataStripError, caplog: pytest.LogCaptureFixture) -> None:
    assert isinstance(error, MetadataUnavailableError)
    assert error.reason == UNAVAILABLE_REASON == "sanitize_metadata_unavailable"
    assert error.__cause__ is None and error.__context__ is None
    shown = "".join(traceback.format_exception(error)) + repr(error) + str(error.args)
    assert PLANT not in shown and PLANT not in caplog.text


def planted_run(error: BaseException) -> object:
    def run(*args: object, **kwargs: object) -> object:
        raise error

    return run


def test_the_reasons_are_two_fixed_labels() -> None:
    assert issubclass(MetadataUnavailableError, MetadataStripError)
    assert {RESIDUAL_REASON, UNAVAILABLE_REASON} == {
        "sanitize_metadata_residual",
        "sanitize_metadata_unavailable",
    }


def test_a_missing_working_copy_is_unavailable(
    tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    caplog.set_level(logging.DEBUG)
    with pytest.raises(MetadataStripError) as caught:
        strip_metadata(tmp_path / f"{PLANT}.jpg", rules())
    assert_unavailable(caught.value, caplog)


def test_a_directory_is_unavailable(tmp_path: Path, caplog: pytest.LogCaptureFixture) -> None:
    folder = tmp_path / f"{PLANT}.jpg"
    folder.mkdir()
    with pytest.raises(MetadataStripError) as caught:
        strip_metadata(folder, rules())
    assert_unavailable(caught.value, caplog)


def test_a_symbolic_link_is_unavailable(tmp_path: Path, caplog: pytest.LogCaptureFixture) -> None:
    target = seeded(tmp_path, "jpg")
    link = tmp_path / f"{PLANT}.jpg"
    link.symlink_to(target)
    with pytest.raises(MetadataStripError) as caught:
        strip_metadata(link, rules())
    assert_unavailable(caught.value, caplog)


@pytest.mark.parametrize(
    "failure",
    [
        FileNotFoundError(2, PLANT, f"/{PLANT}/exiftool"),
        PermissionError(13, PLANT, f"/{PLANT}/exiftool"),
        subprocess.TimeoutExpired([PLANT], 1),
    ],
    ids=["missing", "not-executable", "timeout"],
)
def test_exiftool_that_cannot_run_is_unavailable(
    failure: BaseException,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    path = seeded(tmp_path, "jpg")
    caplog.set_level(logging.DEBUG)
    monkeypatch.setattr(exif.subprocess, "run", planted_run(failure))
    with pytest.raises(MetadataStripError) as caught:
        strip_metadata(path, rules())
    assert_unavailable(caught.value, caplog)
    with pytest.raises(MetadataStripError) as caught:
        read_tags(path)
    assert_unavailable(caught.value, caplog)


def test_a_tag_listing_that_cannot_run_is_unavailable(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    exif._known_tags.cache_clear()
    monkeypatch.setattr(exif.subprocess, "run", planted_run(FileNotFoundError(2, PLANT, PLANT)))
    try:
        with pytest.raises(MetadataStripError) as caught:
            log_field(Tag("EXIF", "IFD0", "Artist", PLANT))
    finally:
        exif._known_tags.cache_clear()
    assert_unavailable(caught.value, caplog)


def write_call(args: list[str]) -> bool:
    return tuple(args[: len(exif._WRITE_ARGS)]) == exif._WRITE_ARGS


def test_a_rewrite_that_cannot_run_is_unavailable(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    path = seeded(tmp_path, "jpg")
    real = exif._exiftool

    def unrunnable_write(args: list[str]) -> subprocess.CompletedProcess[bytes] | None:
        return None if write_call(args) else real(args)

    monkeypatch.setattr(exif, "_exiftool", unrunnable_write)
    with pytest.raises(MetadataStripError) as caught:
        strip_metadata(path, rules())
    assert_unavailable(caught.value, caplog)


def finished(code: int, out: bytes = b"") -> subprocess.CompletedProcess[bytes]:
    return subprocess.CompletedProcess([], code, out, b"")


@pytest.mark.parametrize(
    "answer",
    [finished(1), finished(0, b"not json"), finished(0, b"[{}]")],
    ids=["non-zero-exit", "unparseable", "no-file-type"],
)
def test_a_read_exiftool_cannot_account_for_stays_residual(
    answer: subprocess.CompletedProcess[bytes], tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    path = seeded(tmp_path, "jpg")
    monkeypatch.setattr(exif, "_exiftool", lambda args: answer)
    with pytest.raises(MetadataStripError) as caught:
        strip_metadata(path, rules())
    error = caught.value
    assert not isinstance(error, MetadataUnavailableError)
    assert error.reason == RESIDUAL_REASON
    assert error.__cause__ is None and error.__context__ is None


def test_a_rewrite_that_exits_non_zero_stays_residual(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    path = seeded(tmp_path, "jpg")
    real = exif._exiftool

    def failing_write(args: list[str]) -> subprocess.CompletedProcess[bytes] | None:
        return finished(1) if write_call(args) else real(args)

    monkeypatch.setattr(exif, "_exiftool", failing_write)
    with pytest.raises(MetadataStripError) as caught:
        strip_metadata(path, rules())
    assert not isinstance(caught.value, MetadataUnavailableError)
    assert caught.value.reason == RESIDUAL_REASON


def test_the_unavailable_error_shows_only_its_fixed_text() -> None:
    error = MetadataUnavailableError("metadata strip: exiftool could not be run")
    assert PLANT not in surfaces(error)
    assert error.__cause__ is None and error.__context__ is None
