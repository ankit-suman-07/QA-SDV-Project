"""Apply the local security and DTC extensions to the verified upstream tree."""

from pathlib import Path
import re


def replace(path, pattern, replacement):
    file = Path(path)
    text, count = re.subn(pattern, lambda _: replacement, file.read_text(), flags=re.MULTILINE)
    if count != 1:
        raise ValueError(f"unexpected pinned source layout in {path}")
    file.write_text(text)


security = "cda-plugin-security/src/default_security_plugin.rs"
replace(security, r'^    if payload\.client_secret != "[^"]+" \{$', '''    let id = std::env::var("SDV_CDA_CLIENT_ID").map_err(|_| AuthError::WrongCredentials)?;
    let secret = std::env::var("SDV_CDA_CLIENT_SECRET").map_err(|_| AuthError::WrongCredentials)?;
    if secret.len() < 32 || payload.client_id != id || payload.client_secret != secret {''')
replace(security, r'^static KEYS: LazyLock<Keys> = LazyLock::new\(\|\| \{\n[^\n]+\n[^\n]+\n\}\);$', '''static KEYS: LazyLock<Keys> = LazyLock::new(|| {
    let secret = std::env::var("SDV_CDA_SIGNING_KEY").expect("SDV_CDA_SIGNING_KEY required");
    assert!(secret.len() >= 32, "SDV_CDA_SIGNING_KEY is too short");
    Keys::new(secret.as_bytes())
});''')
replace(security, r'^            exp: 2_000_000_000,.*$', '''            exp: std::time::SystemTime::now()
                .duration_since(std::time::UNIX_EPOCH)
                .expect("valid UTC clock").as_secs() as usize + 300,''')
replace(security, r'^        \(StatusCode::OK, Json\(AuthBody::new\(token, claims\.exp\)\)\)\.into_response\(\)$',
        '        (StatusCode::OK, Json(AuthBody::new(token, 300))).into_response()')

decoder = "cda-core/src/diag_kernel/payload_decode.rs"
replace(decoder,
        r'(?s:    let record = dtc_dop\n        \.dtcs\(\).*?        \)\)\)\?;\n\n    data\.insert\(\n        param_name\.to_owned\(\),\n        DiagDataTypeContainer::DtcStruct\(DiagDataContainerDtc \{\n            code,.*?            severity: record\.level\(\)\.unwrap_or_default\(\),)',
        '''    let record = dtc_dop.dtcs()
        .and_then(|dtcs| dtcs.iter().find(|dtc| dtc.trouble_code() == code));
    let (display_code, fault_name, severity) = if let Some(record) = record {
        (
            record.display_trouble_code().map(ToOwned::to_owned),
            record.text().and_then(|text| text.value().map(ToOwned::to_owned)).unwrap_or_default(),
            record.level().unwrap_or_default(),
        )
    } else {
        let name = match code {
            0xF1D001 => "SDV LiDAR obstruction",
            0xF1D002 => "SDV LiDAR sensor failure",
            _ => return Err(DiagServiceError::BadPayload(format!(
                "No DTC with code {code:X} found in DTC references",
            ))),
        };
        (None, name.to_owned(), 0)
    };

    data.insert(
        param_name.to_owned(),
        DiagDataTypeContainer::DtcStruct(DiagDataContainerDtc {
            code,
            display_code,
            fault_name,
            severity,''')
