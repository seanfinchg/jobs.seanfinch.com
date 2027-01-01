from typing import cast

from jobfinder.defense import DEFENSE_SURVEILLANCE_COMPANIES, is_defense_surveillance


def test_known_defense_primes_are_flagged() -> None:
    for company in ["Lockheed Martin", "Northrop Grumman", "General Dynamics", "RTX", "Leidos"]:
        assert is_defense_surveillance(company), company


def test_surveillance_companies_are_flagged_even_though_not_classic_defense() -> None:
    for company in ["Clearview AI", "Axon", "Palantir"]:
        assert is_defense_surveillance(company), company


def test_case_and_whitespace_insensitive() -> None:
    assert is_defense_surveillance("  lockheed martin  ")
    assert is_defense_surveillance("PALANTIR")


def test_unrelated_company_is_not_flagged() -> None:
    assert not is_defense_surveillance("Some Random Startup LLC")


def test_every_entry_is_stored_normalized() -> None:
    # is_defense_surveillance() lowercases and strips its input before the lookup, so an entry
    # with capitals or stray whitespace could never match anything.
    for entry in DEFENSE_SURVEILLANCE_COMPANIES:
        assert entry == entry.strip().lower(), entry


def test_no_entry_is_empty() -> None:
    # An empty entry would make a posting with a blank company name match.
    assert all(entry.strip() for entry in DEFENSE_SURVEILLANCE_COMPANIES)


def test_list_is_not_empty() -> None:
    assert len(DEFENSE_SURVEILLANCE_COMPANIES) > 0


def test_every_entry_matches_itself_in_any_case() -> None:
    for entry in DEFENSE_SURVEILLANCE_COMPANIES:
        assert is_defense_surveillance(entry), entry
        assert is_defense_surveillance(entry.upper()), entry
        assert is_defense_surveillance(f"  {entry.title()}\t"), entry


def test_empty_and_missing_names_are_not_flagged() -> None:
    for company in ["", "   ", "\t\n"]:
        assert not is_defense_surveillance(company), repr(company)
    # Real postings sometimes carry no company at all.
    assert not is_defense_surveillance(cast(str, None))


def test_substring_of_a_listed_name_does_not_match() -> None:
    # The lookup is exact, not a substring search.
    assert not is_defense_surveillance("Lockheed Martin Holdings Group")
    assert not is_defense_surveillance("Lockheed Martin"[:-1])
