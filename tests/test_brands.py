from pathlib import Path

from scripts.brands import brands_for, fix_spelling, load_brands


def _registry(tmp_path: Path) -> Path:
    p = tmp_path / "brands.yaml"
    p.write_text(
        "acme:\n"
        "  name: Acmeflow\n"
        "  aliases: [AcmeFlow, Acme Flow]\n"
        "  match: [acmeflow, acme flow]\n"
    )
    return p


class TestRegistry:
    def test_loads_entries(self, tmp_path):
        (b,) = load_brands(_registry(tmp_path))
        assert b.name == "Acmeflow" and b.aliases == ("AcmeFlow", "Acme Flow")

    def test_missing_registry_is_empty(self, tmp_path):
        assert load_brands(tmp_path / "nope.yaml") == []

    def test_repo_registry_spells_deepvue(self):
        names = {b.key: b.name for b in load_brands()}
        assert names["deepvue"] == "Deepvue"


class TestMatching:
    def test_matches_title_case_insensitively(self, tmp_path):
        brands = load_brands(_registry(tmp_path))
        assert brands_for(["The ACMEFLOW full demo"], brands) == brands
        assert brands_for(["Unrelated video"], brands) == []


class TestFixSpelling:
    def test_rewrites_aliases_and_casing(self, tmp_path):
        brands = load_brands(_registry(tmp_path))
        spec = {"title": "AcmeFlow: A Daily Routine", "rows": ["Open acme  flow", "ACMEFLOW AI"]}
        out = fix_spelling(spec, brands)
        assert out == {
            "title": "Acmeflow: A Daily Routine",
            "rows": ["Open Acmeflow", "Acmeflow AI"],
        }

    def test_leaves_domains_paths_and_longer_words(self, tmp_path):
        brands = load_brands(_registry(tmp_path))
        text = "Go to beta.acmeflow.com or acmeflow.io; see acmeflowing and @acmeflow"
        assert fix_spelling(text, brands) == text

    def test_no_brands_is_a_no_op(self):
        assert fix_spelling({"a": "AcmeFlow"}, []) == {"a": "AcmeFlow"}


class TestRepoRegistry:
    def test_ordinary_phrase_is_not_rewritten(self):
        text = "It gives a deep view of the market."
        assert fix_spelling(text, load_brands()) == text

    def test_hyphenated_brand_is_fixed(self):
        assert fix_spelling("A DeepVue-based scan", load_brands()) == "A Deepvue-based scan"
