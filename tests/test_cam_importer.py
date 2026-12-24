import importlib.util
from pathlib import Path


def _load_converter():
    path = Path(__file__).resolve().parent.parent / "tools" / "cam_importer" / "convert.py"
    spec = importlib.util.spec_from_file_location("cam_convert", path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def test_cd_track_mapping():
    conv = _load_converter()
    assert conv.cd_track_to_test_part(1, 1) == (1, 1)
    assert conv.cd_track_to_test_part(1, 4) == (1, 4)
    assert conv.cd_track_to_test_part(1, 5) == (2, 1)
    assert conv.cd_track_to_test_part(1, 8) == (2, 4)
    assert conv.cd_track_to_test_part(2, 1) == (3, 1)
    assert conv.cd_track_to_test_part(2, 8) == (4, 4)


def test_parse_cam7_14_members():
    conv = _load_converter()
    assert conv.parse_cam_member(7, "Cambridge ielts 7/CD1/01-AudioTrack 01.mp3") == (1, 1)
    assert conv.parse_cam_member(7, "Cambridge ielts 7/CD2/08-AudioTrack 08.mp3") == (4, 4)
    assert conv.parse_cam_member(8, "Cambridge ielts 8/CD1/Track 5.mp3") == (2, 1)
    assert conv.parse_cam_member(9, "Cambridge IELTS 9 Student's Book/Test3,Part2.mp3") == (3, 2)
    assert conv.parse_cam_member(10, "Cambridge-IELTS-10/IELTS 10 Test 4 Section 3.mp3") == (4, 3)
    assert conv.parse_cam_member(11, "Cambridge IELTS 11/IELTS11_Test2_Section4.mp3") == (2, 4)
    # Cam 12 Academic files are numbered Test 5..8 -> Test 1..4
    assert conv.parse_cam_member(12, "Cambridge IELTS 12/Audio/Test 5 Section 1.mp3") == (1, 1)
    assert conv.parse_cam_member(12, "Cambridge IELTS 12/Audio/Test 8 Section 4.mp3") == (4, 4)
    # Cam 13 filters out macOS junk
    assert conv.parse_cam_member(13, "Cam 13/__MACOSX/._IELTS13-Tests1-4CD2Track_05.mp3") is None
    assert conv.parse_cam_member(13, "Cam 13/IELTS13-Tests1-4CD2Track_05.mp3") == (4, 1)
    assert conv.parse_cam_member(14, "Cambridge IELTS 14_Daisy/Cambridge 14 audio/C14T3S2.mp3") == (3, 2)
