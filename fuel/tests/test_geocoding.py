from fuel.services.geocoding import normalize_city


def test_normalize_city_aliases_and_whitespace() -> None:
    assert normalize_city("  St.  Louis-Twp. ") == "SAINT LOUIS TOWNSHIP"
    assert normalize_city("Ft. Worth") == "FORT WORTH"
