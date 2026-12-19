from backend.engine.textutil import is_tag, norm, sim
from backend.parsers.ga import parse_ga
from backend.parsers.lists import parse_label_list, parse_wire_list
from eval.synth import Faults, files_for


def test_confusable_normalisation():
    assert norm("KMI") == norm("KM1")
    assert sim("VSDI", "VSD1") > 0.95
    assert is_tag("CB41") and not is_tag("a very long sentence of words")


def test_ga_parse_recovers_rails_and_order(spec):
    f = files_for(spec, Faults())
    ga = parse_ga(f["ga"][1], f["ga"][0])
    assert ga.parse_confidence == "HIGH"
    assert [[d for d in rail] for rail in ga.rails] == spec.rails


def test_list_parsers(spec):
    f = files_for(spec, Faults())
    labels = parse_label_list(f["label_list"][1], f["label_list"][0])
    wires = parse_wire_list(f["wire_list"][1], f["wire_list"][0])
    assert labels.rows and wires.rows
    assert labels.mapping_confidence >= 0.8 and wires.mapping_confidence >= 0.8
    assert {w["ferrule"] for w in wires.rows} == {w[3] for w in spec.wires}
