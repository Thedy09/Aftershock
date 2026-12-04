"""Seal (commit) and reveal Aftershock forecasts on Solana.

The keypair path comes from SOLANA_KEYPAIR (never committed, never printed).
"""
from __future__ import annotations

import hashlib
import json
import os
import secrets
import struct
import time
from pathlib import Path

import httpx
from solders.hash import Hash
from solders.instruction import AccountMeta, Instruction
from solders.keypair import Keypair
from solders.message import Message
from solders.pubkey import Pubkey
from solders.transaction import Transaction

PROGRAM_ID = Pubkey.from_string(os.getenv("AFTERSHOCK_PROGRAM_ID", "G9RanjtCjaC52CJkNqcgfZnQLQf2UJtcvLTwVcG8j7nU"))
SYSTEM = Pubkey.from_string("11111111111111111111111111111111")
DISC = {
    "init_forecaster": bytes([102, 89, 61, 145, 226, 22, 249, 179]),
    "commit": bytes([223, 140, 142, 165, 229, 208, 156, 74]),
    "reveal": bytes([9, 35, 59, 190, 167, 249, 76, 115]),
}
FORECASTER_DISC = bytes([21, 51, 9, 187, 143, 112, 107, 40])


def commitment(fid: int, pool: Pubkey, ws: int, we: int, mmc: int, pbps: int, salt: bytes) -> bytes:
    return hashlib.sha256(struct.pack("<Q", fid) + bytes(pool) + struct.pack("<qqHH", ws, we, mmc, pbps) + salt).digest()


class Sealer:
    def __init__(self, rpc: str | None = None, keypair_path: str | None = None):
        self.rpc = rpc or os.getenv("SOLANA_RPC_URL", "https://api.devnet.solana.com")
        path = keypair_path or os.getenv("SOLANA_KEYPAIR")
        if not path:
            raise RuntimeError("SOLANA_KEYPAIR is not set")
        self.kp = Keypair.from_bytes(bytes(json.loads(Path(path).expanduser().read_text())))
        self.http = httpx.Client(timeout=30)

    @property
    def authority(self) -> Pubkey:
        return self.kp.pubkey()

    def forecaster_pda(self) -> Pubkey:
        return Pubkey.find_program_address([b"forecaster", bytes(self.authority)], PROGRAM_ID)[0]

    def forecast_pda(self, fid: int) -> Pubkey:
        return Pubkey.find_program_address([b"forecast", bytes(self.forecaster_pda()), struct.pack("<Q", fid)], PROGRAM_ID)[0]

    def _rpc(self, method, params):
        r = self.http.post(self.rpc, json={"jsonrpc": "2.0", "id": 1, "method": method, "params": params}).json()
        if "error" in r:
            raise RuntimeError(r["error"])
        return r["result"]

    def _send(self, ix: Instruction) -> str:
        bh = Hash.from_string(self._rpc("getLatestBlockhash", [{"commitment": "confirmed"}])["value"]["blockhash"])
        tx = Transaction([self.kp], Message([ix], self.authority), bh)
        import base64
        sig = self._rpc("sendTransaction", [base64.b64encode(bytes(tx)).decode(), {"encoding": "base64", "preflightCommitment": "confirmed"}])
        for _ in range(60):
            st = self._rpc("getSignatureStatuses", [[sig]])["value"][0]
            if st and st.get("confirmationStatus") in ("confirmed", "finalized"):
                if st.get("err"):
                    raise RuntimeError(f"tx failed {sig}: {st['err']}")
                return sig
            time.sleep(1)
        raise RuntimeError(f"tx not confirmed {sig}")

    def forecaster_state(self) -> dict | None:
        info = self._rpc("getAccountInfo", [str(self.forecaster_pda()), {"encoding": "base64", "commitment": "confirmed"}])["value"]
        if not info:
            return None
        import base64
        raw = base64.b64decode(info["data"][0])
        assert raw[:8] == FORECASTER_DISC
        o = 8 + 32 + 32
        next_id, committed, resolved, hits, brier_sum = struct.unpack_from("<QQQQQ", raw, o)
        return {"next_id": next_id, "committed": committed, "resolved": resolved, "hits": hits, "brier_sum": brier_sum}

    def init_forecaster(self, model_hash: bytes) -> str:
        ix = Instruction(PROGRAM_ID, DISC["init_forecaster"] + model_hash, [
            AccountMeta(self.forecaster_pda(), False, True), AccountMeta(self.authority, True, True),
            AccountMeta(SYSTEM, False, False)])
        return self._send(ix)

    def commit(self, pool: str, window_start: int, window_end: int, min_mag: float, prob: float) -> dict:
        st = self.forecaster_state()
        fid = st["next_id"]
        pbps = int(round(prob * 10_000))
        mmc = int(round(min_mag * 100))
        salt = secrets.token_bytes(32)
        pk = Pubkey.from_string(pool)
        c = commitment(fid, pk, window_start, window_end, mmc, pbps, salt)
        data = DISC["commit"] + bytes(pk) + struct.pack("<qqH", window_start, window_end, mmc) + c
        ix = Instruction(PROGRAM_ID, data, [
            AccountMeta(self.forecaster_pda(), False, True), AccountMeta(self.forecast_pda(fid), False, True),
            AccountMeta(self.authority, True, True), AccountMeta(SYSTEM, False, False)])
        sig = self._send(ix)
        # salt + probability stay private until reveal (stored by the caller)
        return {"id": fid, "pool": pool, "window_start": window_start, "window_end": window_end,
                "min_magnitude": min_mag, "probability_bps": pbps, "salt": salt.hex(),
                "commitment": c.hex(), "commit_sig": sig, "forecast_account": str(self.forecast_pda(fid))}

    def reveal(self, rec: dict, outcome: bool, evidence_hash: bytes) -> str:
        data = DISC["reveal"] + struct.pack("<H", rec["probability_bps"]) + bytes.fromhex(rec["salt"]) + \
            bytes([1 if outcome else 0]) + evidence_hash
        ix = Instruction(PROGRAM_ID, data, [
            AccountMeta(self.forecaster_pda(), False, True), AccountMeta(self.forecast_pda(rec["id"]), False, True),
            AccountMeta(self.authority, True, False)])
        return self._send(ix)
