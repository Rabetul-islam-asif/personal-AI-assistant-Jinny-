//! Wire protocol codecs matching `protocol/jinni-driver.v1.json` and `jini/desktop/protocol.py`.

use hmac::{Hmac, Mac};
use serde::{Deserialize, Serialize};
use serde_json::Value;
use sha2::Sha256;
use std::time::{SystemTime, UNIX_EPOCH};
use uuid::Uuid;

pub const MEDIA_HEADER_SIZE: usize = 13;
pub const MEDIA_KIND_SCREEN_FRAME: u8 = 1;
pub const MEDIA_KIND_ROI_DELTA: u8 = 2;
pub const PROOF_DOMAIN: &[u8] = b"jinni driver\n";

type HmacSha256 = Hmac<Sha256>;

pub fn now_secs() -> f64 {
    SystemTime::now()
        .duration_since(UNIX_EPOCH)
        .map(|d| d.as_secs_f64())
        .unwrap_or(0.0)
}

pub fn compute_owner_proof(driver_token: &str, owner_nonce: &str) -> Result<String, &'static str> {
    if driver_token.is_empty() {
        return Err("driver_token must not be empty");
    }
    if !(16..=128).contains(&owner_nonce.len()) {
        return Err("owner_nonce must be 16..128 bytes");
    }
    let mut mac = HmacSha256::new_from_slice(driver_token.as_bytes()).map_err(|_| "invalid key")?;
    mac.update(PROOF_DOMAIN);
    mac.update(owner_nonce.as_bytes());
    Ok(hex::encode(mac.finalize().into_bytes()))
}

pub fn verify_owner_proof(driver_token: &str, owner_nonce: &str, proof_hex: &str) -> bool {
    if proof_hex.len() != 64 || driver_token.is_empty() || !(16..=128).contains(&owner_nonce.len()) {
        return false;
    }
    let Ok(provided) = hex::decode(proof_hex) else {
        return false;
    };
    let Ok(mut mac) = HmacSha256::new_from_slice(driver_token.as_bytes()) else {
        return false;
    };
    mac.update(PROOF_DOMAIN);
    mac.update(owner_nonce.as_bytes());
    mac.verify_slice(&provided).is_ok()
}

pub fn pack_media_frame(kind: u8, ts: f64, seq: u32, payload: &[u8]) -> Result<Vec<u8>, &'static str> {
    if kind != MEDIA_KIND_SCREEN_FRAME && kind != MEDIA_KIND_ROI_DELTA {
        return Err("unsupported media kind");
    }
    if !ts.is_finite() || ts < 0.0 {
        return Err("invalid timestamp");
    }
    let mut out = Vec::with_capacity(MEDIA_HEADER_SIZE + payload.len());
    out.push(kind);
    out.extend_from_slice(&ts.to_be_bytes());
    out.extend_from_slice(&seq.to_be_bytes());
    out.extend_from_slice(payload);
    Ok(out)
}

#[cfg(test)]
pub fn unpack_media_frame(packet: &[u8]) -> Result<(u8, f64, u32, &[u8]), &'static str> {
    if packet.len() < MEDIA_HEADER_SIZE {
        return Err("packet shorter than 13B header");
    }
    let kind = packet[0];
    if kind != MEDIA_KIND_SCREEN_FRAME && kind != MEDIA_KIND_ROI_DELTA {
        return Err("unknown media kind");
    }
    let ts = f64::from_be_bytes(packet[1..9].try_into().unwrap());
    let seq = u32::from_be_bytes(packet[9..13].try_into().unwrap());
    Ok((kind, ts, seq, &packet[MEDIA_HEADER_SIZE..]))
}

#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct Envelope {
    pub id: String,
    #[serde(rename = "type")]
    pub msg_type: String,
    pub ts: f64,
    pub data: Value,
}

impl Envelope {
    pub fn new(msg_type: &str, data: Value, id: Option<String>) -> Self {
        Self {
            id: id.unwrap_or_else(|| Uuid::new_v4().to_string()),
            msg_type: msg_type.to_string(),
            ts: now_secs(),
            data,
        }
    }

    pub fn error(code: &str, message: &str, id: Option<String>) -> Self {
        Self::new(
            "error",
            serde_json::json!({
                "error_code": code,
                "message": message,
            }),
            id,
        )
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn owner_proof_round_trip_and_constant_time_reject() {
        let token = "jinni-secret-token-for-hmac-test";
        let nonce = "0123456789abcdef";
        let proof = compute_owner_proof(token, nonce).unwrap();
        assert_eq!(proof.len(), 64);
        assert!(verify_owner_proof(token, nonce, &proof));
        assert!(verify_owner_proof(token, nonce, &proof.to_uppercase()));
        assert!(!verify_owner_proof(token, "wrong_nonce_01234", &proof));
        assert!(!verify_owner_proof("wrong-token", nonce, &proof));
    }

    #[test]
    fn binary_media_header_matches_python_bdi_struct() {
        let payload = b"\xff\xd8\xff\xe0jpeg";
        let pkt = pack_media_frame(MEDIA_KIND_SCREEN_FRAME, 1700000000.5, 42, payload).unwrap();
        assert_eq!(pkt.len(), 13 + payload.len());
        let (kind, ts, seq, body) = unpack_media_frame(&pkt).unwrap();
        assert_eq!(kind, MEDIA_KIND_SCREEN_FRAME);
        assert!((ts - 1700000000.5).abs() < 1e-9);
        assert_eq!(seq, 42);
        assert_eq!(body, payload);
    }
}
