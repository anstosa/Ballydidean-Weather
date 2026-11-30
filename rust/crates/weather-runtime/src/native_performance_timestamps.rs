//! Deterministic JavaScript ISO timestamp compatibility for offline performance commands.

use jiff::{Span, civil::Date};
use weather_edge::ArchiveWirePrimitives;

use crate::NativeWirePrimitives;

/// Parse the deterministic four-digit ISO subset shared by offline performance commands.
pub(crate) fn supported_date_parse_milliseconds(
    wire: &NativeWirePrimitives,
    value: &str,
) -> Option<i64> {
    let canonical = deterministic_iso_timestamp(value)?;
    wire.parse_explicit_utc_milliseconds(&canonical)
}

/// Normalize one supported deterministic ISO spelling for the strict wire parser.
fn deterministic_iso_timestamp(value: &str) -> Option<String> {
    let bytes = value.as_bytes();
    let year = parse_decimal(bytes, 0, 4)?;
    let mut month = 1;
    let mut day = 1;
    let mut date_end = 4;

    // accept only the optional two-digit month component
    if bytes.get(date_end) == Some(&b'-') {
        month = parse_decimal(bytes, date_end + 1, 2)?;
        date_end += 3;

        // accept only the optional two-digit day component
        if bytes.get(date_end) == Some(&b'-') {
            day = parse_decimal(bytes, date_end + 1, 2)?;
            date_end += 3;
        }
    }

    // reject invalid civil fields before applying Node's bounded day normalization
    if !(1..=12).contains(&month) || !(1..=31).contains(&day) {
        return None;
    }
    let date = normalized_date(year, month, day)?;

    // default deterministic date-only forms to UTC midnight
    if date_end == bytes.len() {
        return Some(format!("{date}T00:00:00.000Z"));
    }

    // admit the deterministic ISO separators without process-local timezone parsing
    if !matches!(bytes.get(date_end), Some(b'T' | b't' | b' ')) {
        return None;
    }
    parse_explicit_time(bytes, date_end + 1, date)
}

/// Normalize one day from a valid month through Jiff's civil calendar arithmetic.
fn normalized_date(year: u32, month: u32, day: u32) -> Option<Date> {
    let year = i16::try_from(year).ok()?;
    let month = i8::try_from(month).ok()?;
    let base = Date::new(year, month, 1).ok()?;
    let day_offset = i64::from(day.checked_sub(1)?);
    let span = Span::new().try_days(day_offset).ok()?;
    base.checked_add(span).ok()
}

/// Parse an explicit-offset time and rebuild the spelling accepted by the strict Jiff owner.
fn parse_explicit_time(bytes: &[u8], time_start: usize, mut date: Date) -> Option<String> {
    let hour = parse_decimal(bytes, time_start, 2)?;

    // require the ISO hour-minute delimiter
    if bytes.get(time_start + 2) != Some(&b':') {
        return None;
    }
    let minute = parse_decimal(bytes, time_start + 3, 2)?;
    let mut cursor = time_start + 5;
    let mut second = 0;
    let mut fraction = None;

    // admit optional seconds before any fractional component
    if bytes.get(cursor) == Some(&b':') {
        second = parse_decimal(bytes, cursor + 1, 2)?;
        cursor += 3;

        // admit arbitrary decimal precision while retaining milliseconds
        if bytes.get(cursor) == Some(&b'.') {
            let start = cursor + 1;
            cursor = start;

            // scan the complete fraction so trailing non-digits cannot be hidden
            while bytes.get(cursor).is_some_and(u8::is_ascii_digit) {
                cursor += 1;
            }

            // require at least one fractional digit
            if cursor == start {
                return None;
            }
            fraction = Some(&bytes[start..cursor]);
        }
    }

    // reject invalid clock fields before normalizing the sole 24:00 exception
    if hour > 24 || minute > 59 || second > 59 {
        return None;
    }

    // Node admits 24:00 only when every represented sub-hour field is zero
    if hour == 24 {
        if minute != 0
            || second != 0
            || fraction.is_some_and(|digits| digits.iter().any(|digit| *digit != b'0'))
        {
            return None;
        }
        date = date.checked_add(Span::new().try_days(1).ok()?).ok()?;
    }

    let (zone_sign, zone_hour, zone_minute) = parse_explicit_zone(bytes, cursor)?;
    let millisecond = truncated_millisecond(fraction.unwrap_or_default());

    // spell the normalized next-day midnight instead of retaining hour twenty-four
    let normalized_hour = if hour == 24 { 0 } else { hour };
    Some(format!(
        "{date}T{normalized_hour:02}:{minute:02}:{second:02}.{millisecond:03}{zone_sign}{zone_hour:02}:{zone_minute:02}"
    ))
}

/// Parse a terminal UTC designator or signed compact/colon offset.
fn parse_explicit_zone(bytes: &[u8], cursor: usize) -> Option<(char, u32, u32)> {
    // canonicalize either UTC designator to the strict parser's accepted spelling
    if matches!(bytes.get(cursor), Some(b'Z' | b'z')) {
        return (cursor + 1 == bytes.len()).then_some(('+', 0, 0));
    }

    // admit only an explicit signed offset after the UTC designator case
    let sign = match bytes.get(cursor) {
        // retain the supplied direction while normalizing offset punctuation
        Some(b'+') => '+',
        Some(b'-') => '-',
        _ => return None,
    };
    let zone_hour = parse_decimal(bytes, cursor + 1, 2)?;
    let (zone_minute, zone_end) = if bytes.get(cursor + 3) == Some(&b':') {
        // parse the colon offset form
        (parse_decimal(bytes, cursor + 4, 2)?, cursor + 6)
    } else {
        // parse the compact offset form
        (parse_decimal(bytes, cursor + 3, 2)?, cursor + 5)
    };

    // reject trailing bytes and offsets outside Node's bounded fields
    if zone_end != bytes.len() || zone_hour > 23 || zone_minute > 59 {
        return None;
    }
    Some((sign, zone_hour, zone_minute))
}

/// Read one exact-width ASCII decimal without accepting signs or Unicode digits.
fn parse_decimal(bytes: &[u8], start: usize, width: usize) -> Option<u32> {
    let end = start.checked_add(width)?;
    let digits = bytes.get(start..end)?;
    let mut value = 0_u32;

    // accumulate only ASCII digits within the requested fixed width
    for digit in digits {
        if !digit.is_ascii_digit() {
            return None;
        }
        value = value
            .checked_mul(10)?
            .checked_add(u32::from(*digit - b'0'))?;
    }
    Some(value)
}

/// Truncate an arbitrary decimal fraction to Node's three millisecond digits.
fn truncated_millisecond(fraction: &[u8]) -> u32 {
    let mut millisecond = 0_u32;

    // consume at most three digits and right-pad shorter fractions with zeroes
    for index in 0..3 {
        millisecond *= 10;

        // preserve the next represented digit when one exists
        if let Some(digit) = fraction.get(index) {
            millisecond += u32::from(*digit - b'0');
        }
    }
    millisecond
}

#[cfg(test)]
mod tests {
    use std::process::Command;

    use super::*;

    /// Compare the complete supported matrix directly with the compiled Node runtime.
    #[test]
    fn supported_deterministic_iso_matrix_matches_node_date_parse() {
        let values = [
            "0000",
            "2026",
            "2026-10",
            "2026-10-08",
            "2026-02-30",
            "2026T02:02:03Z",
            "2026-10T02:02:03Z",
            "2026-10-08T02:02Z",
            "2026-10-08t02:02:03.004z",
            "2026-10-08 02:02:03Z",
            "2026-10-08T02:02:03.123456789012345Z",
            "2026-10-08T02:02+0100",
            "2026-10-08T02:02:03.004-07:00",
            "2026-10-08T24:00Z",
            "2026-10-08T24:00:00.000000Z",
            "2026-10-31T24:00+00:00",
            "2026-00",
            "2026-13",
            "2026-10-00",
            "2026-10-32",
            "2026-10-08T25:00Z",
            "2026-10-08T23:60Z",
            "2026-10-08T23:59:60Z",
            "2026-10-08T23:59:59+24:00",
            "2026-10-08T23:59:59+23:60",
            "2026-10-08T23:59.123Z",
            "2026-10-08T23:59:59.Z",
            "2026-10-08T23:59:59,123Z",
            "2026-10-08T24:00:00.0001Z",
        ];
        let node_values = node_date_parse(&values);
        let wire = NativeWirePrimitives::new();

        // parse every matrix entry through the single native compatibility owner
        let native_values: Vec<_> = values
            .iter()
            .map(|value| supported_date_parse_milliseconds(&wire, value))
            .collect();

        assert_eq!(native_values, node_values);
    }

    /// Preserve the deliberate gap for process-dependent and expanded-year grammar.
    #[test]
    fn process_dependent_and_expanded_grammar_remain_unsupported() {
        let wire = NativeWirePrimitives::new();

        // keep grammars that require local or legacy parsing outside this deterministic owner
        for value in [
            "2026-10-08T23:59",
            "2026/10/08",
            "October 8, 2026",
            "+010000-01-01T00:00:00.000Z",
        ] {
            assert_eq!(supported_date_parse_milliseconds(&wire, value), None);
        }
    }

    /// Invoke Node once and decode its nullable millisecond results for the supplied matrix.
    fn node_date_parse(values: &[&str]) -> Vec<Option<i64>> {
        let input = serde_json::to_string(values).expect("serialize Node timestamp matrix");
        let output = Command::new("node")
            .args([
                "--input-type=module",
                "--eval",
                "const values = JSON.parse(process.argv[1]); console.log(JSON.stringify(values.map(value => { const milliseconds = Date.parse(value); return Number.isNaN(milliseconds) ? null : milliseconds; })));",
                &input,
            ])
            .output()
            .expect("invoke compiled Node Date.parse oracle");

        assert!(
            output.status.success(),
            "Node Date.parse oracle failed: {}",
            String::from_utf8_lossy(&output.stderr)
        );
        serde_json::from_slice(&output.stdout).expect("decode Node timestamp oracle output")
    }
}
