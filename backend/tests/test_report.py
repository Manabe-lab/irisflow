"""The workspace report: gating tree, a plot of every gate and statistics, as PDF / PowerPoint / PNG / JPEG."""

import io
import zipfile

import pytest
from fastapi.testclient import TestClient
from PIL import Image

from cytowb import report
from cytowb.api import create_app
from cytowb.engine import Engine, Gate, StatNode
from cytowb.transforms import TransformSpec


@pytest.fixture()
def workspace(fcs_path, tmp_path):
    engine = Engine(cache_dir=tmp_path)
    s = engine.add_sample(str(fcs_path))
    engine.set_transform("BV421-A", TransformSpec(kind="biex"))
    cells = engine.add_gate(s.id, Gate(name="Cells", kind="polygon", x_channel="FSC-A", y_channel="SSC-A",
                                       vertices=[[40_000, 10_000], [130_000, 10_000], [130_000, 90_000], [40_000, 90_000]]))
    engine.add_gate(s.id, Gate(name="楕円 Ellipse", kind="ellipse", x_channel="FSC-A", y_channel="SSC-A", parent_id=cells.id,
                               vertices=[[80_000, 40_000], [110_000, 50_000], [75_000, 55_000]]))
    cd4 = engine.add_gate(s.id, Gate(name="CD4+", kind="range", x_channel="BV421-A", parent_id=cells.id, vertices=[[3_000, 0], [1e12, 0]],
                                     stat_nodes=[StatNode(stat="median", channel="BV421-A"), StatNode(stat="freq_of", of=None), StatNode(stat="count")]))
    rect = engine.add_gate(s.id, Gate(name="Box", kind="rect", x_channel="BV421-A", y_channel="APC-A", parent_id=cells.id, vertices=[[-1e12, 500], [3_000, 1e12]]))
    for q in (1, 2, 3, 4):
        engine.add_gate(s.id, Gate(name=f"Q{q}: a long name of a quadrant population", kind="quad", quadrant=q, link_id="x", x_channel="BV421-A", y_channel="APC-A",
                                   parent_id=cells.id, vertices=[[3_000, 3_000]]))
    for q in (1, 2, 3, 4):
        engine.add_gate(s.id, Gate(name=f"C{q}", kind="quad", curly=True, quadrant=q, link_id="y", x_channel="BV421-A", y_channel="APC-A", parent_id=cells.id, vertices=[[3_000, 3_000]]))
    engine.add_gate(s.id, Gate(name="Not CD4", kind="bool", op="not", operands=[cd4.id], parent_id=cells.id))
    assert rect.id in s.gates
    return engine, s


def test_report_formats(workspace):
    engine, s = workspace
    client = TestClient(create_app(engine))
    pdf = client.post("/api/report", json={"sample_ids": [s.id], "format": "pdf"})
    assert pdf.status_code == 200, pdf.text
    assert pdf.content.startswith(b"%PDF") and pdf.headers["x-extension"] == "pdf"
    # tree page + one page of plots (7 plots: polygon, ellipse, range, rect, two quadrants; the boolean gate has none)
    assert pdf.content.count(b"/Type /Page\n") + pdf.content.count(b"/Type /Page ") >= 2
    assert b"Cells" in pdf.content or len(pdf.content) > 20_000  # text is embedded, not drawn as a picture
    # one page: a picture; more pages: a ZIP of numbered pictures
    one = client.post("/api/report", json={"sample_ids": [s.id], "format": "png", "plots": False})
    assert one.headers["content-type"] == "image/png" and Image.open(io.BytesIO(one.content)).size == (int(report.PAGE[0] * 150), int(report.PAGE[1] * 150))
    jpg = client.post("/api/report", json={"sample_ids": [s.id], "format": "jpeg", "tree": False})
    assert jpg.headers["x-extension"] == "jpg" and Image.open(io.BytesIO(jpg.content)).format == "JPEG"
    both = client.post("/api/report", json={"sample_ids": [s.id, s.id], "format": "jpeg"})
    assert both.headers["x-extension"] == "zip"
    names = zipfile.ZipFile(io.BytesIO(both.content)).namelist()
    assert names == [f"report_{i:03d}.jpg" for i in range(1, 5)]
    pptx = client.post("/api/report", json={"sample_ids": [s.id], "format": "pptx"})
    from pptx import Presentation

    assert len(Presentation(io.BytesIO(pptx.content)).slides) == 2
    # nothing to write, an unknown sample
    assert client.post("/api/report", json={"sample_ids": [s.id], "format": "pdf", "tree": False, "plots": False}).status_code == 400
    assert client.post("/api/report", json={"sample_ids": ["nope"], "format": "pdf"}).status_code == 404


def test_report_pages(workspace):
    """What goes on the pages: every population in tree order, one plot per shape, the statistics that the tree does not show."""
    engine, s = workspace
    pages = list(report._pages(engine, s, True, True, True))
    assert len(pages) == 2
    text = [t.get_text() for t in pages[0].texts]
    order = list(dict.fromkeys(t for t in text if t in ("All events", "Cells", "楕円 Ellipse", "CD4+", "Box", "Not CD4")))  # the statistics name their population again
    assert order == ["All events", "Cells", "楕円 Ellipse", "CD4+", "Box", "Not CD4"]
    assert f"{engine.count(s, next(g.id for g in s.gates.values() if g.name == 'Cells')):,}" in text
    assert "Median" in text and "Count" not in text  # the count is in the tree already
    axes = [a for a in pages[1].axes if a.axison]
    assert len(axes) == 6  # polygon, ellipse, range, rectangle, quadrant, curly quadrant
    titles = [a.get_title(loc="left") for a in axes]
    assert titles[0] == "All events › Cells" and titles.count("Cells › Quadrants") == 2
    assert axes[2].get_ylabel() == "Count" and "CD4" in axes[2].get_xlabel()  # the range gate: a histogram, the marker in the label
    # a sample without gates has a tree page only
    other = Engine(cache_dir=engine.cache_dir)
    plain = other.add_sample(s.data.path)
    assert len(list(report._pages(other, plain, True, True, True))) == 1
    with pytest.raises(ValueError):
        report.build(other, [plain.id], "pdf", tree=False)
