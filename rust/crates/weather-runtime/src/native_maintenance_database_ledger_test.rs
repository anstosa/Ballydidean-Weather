use super::*;

#[path = "../tests/support/native_maintenance_database_ledger_fixture.rs"]
mod fixture;

/// Compare each three admitted rolling ledger generations against the actual Node projector.
#[test]
fn native_rolling_ledgers_match_actual_predecessor_projection() {
    let fixtures = fixture::projection_fixtures();
    assert_eq!(fixtures.len(), EXPECTED.len());
    // compare the exact predecessor version, history and snapshot clock for every supported generation
    for (fixture, (generation, expected)) in fixtures.iter().zip(EXPECTED) {
        assert_eq!(fixture.generation, *generation);
        let projected = project_native_maintenance_database_ledger_v3(&fixture.input[..]).unwrap();
        assert_eq!(projected, fixture.expected);
        let receipt = read_native_maintenance_database_ledger_bytes(&projected).unwrap();
        assert_eq!(receipt.contract_version, LEDGER_VERSION);
        assert_eq!(receipt.migration_history_sha256, *expected);
        assert_eq!(receipt.snapshot_at, "2026-10-08T12:00:01.000Z");
    }
}
