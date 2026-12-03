from alx_zoning_illegal_homes.mapper.main import write_data_version


def _site(tmp_path, lots_text="{}", lot_files=None):
    """Lay out a small site folder and return the paths write_data_version reads and writes."""
    geojson = tmp_path / "lots.geojson"
    geojson.write_text(lots_text)
    folder = tmp_path / "lots"
    folder.mkdir(exist_ok=True)
    for old in folder.glob("*.json"):
        old.unlink()
    for name, text in (lot_files or {"1.json": "{}"}).items():
        (folder / name).write_text(text)
    return dict(geojson=geojson, lots_dir=folder, path=tmp_path / "data-version.js")


def test_the_page_can_read_the_version(tmp_path):
    paths = _site(tmp_path)
    version = write_data_version(**paths)
    assert paths["path"].read_text() == f'window.DATA_VERSION = "{version}";\n'


def test_the_same_data_keeps_the_same_version(tmp_path):
    first = write_data_version(**_site(tmp_path))
    assert write_data_version(**_site(tmp_path)) == first


def test_any_change_to_the_lot_data_makes_a_new_version(tmp_path):
    base = write_data_version(**_site(tmp_path))
    assert write_data_version(**_site(tmp_path, lots_text='{"a": 1}')) != base
    assert write_data_version(**_site(tmp_path, lot_files={"1.json": '{"a": 1}'})) != base
    assert write_data_version(**_site(tmp_path, lot_files={"2.json": "{}"})) != base
    assert write_data_version(**_site(tmp_path, lot_files={"1.json": "{}", "2.json": "{}"})) != base
