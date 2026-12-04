//! Aftershock forecast registry.
//!
//! A forecaster seals each aftershock forecast *before* its window starts by
//! storing only a SHA-256 commitment. After the window closes, the forecast is
//! revealed (probability + salt), checked against the commitment, resolved
//! with the observed outcome and scored with the Brier score. Because the
//! commitment timestamp comes from the Solana clock, nobody (including the
//! forecaster) can rewrite a forecast after the fact.
//!
//! Commitment = sha256(forecast_id_le || pool || window_start_le ||
//!                     window_end_le || min_magnitude_centi_le ||
//!                     probability_bps_le || salt)
use anchor_lang::prelude::*;
use solana_sha256_hasher::hashv;

declare_id!("G9RanjtCjaC52CJkNqcgfZnQLQf2UJtcvLTwVcG8j7nU");

pub const MAX_BPS: u16 = 10_000;

#[program]
pub mod aftershock {
    use super::*;

    pub fn init_forecaster(ctx: Context<InitForecaster>, model_hash: [u8; 32]) -> Result<()> {
        let f = &mut ctx.accounts.forecaster;
        f.authority = ctx.accounts.authority.key();
        f.model_hash = model_hash;
        f.next_id = 0;
        f.committed = 0;
        f.resolved = 0;
        f.hits = 0;
        f.brier_sum = 0;
        f.bump = ctx.bumps.forecaster;
        Ok(())
    }

    /// Seal a forecast. Only the hash is stored; the probability stays secret.
    pub fn commit(
        ctx: Context<Commit>,
        pool: Pubkey,
        window_start: i64,
        window_end: i64,
        min_magnitude_centi: u16,
        commitment: [u8; 32],
    ) -> Result<()> {
        let now = Clock::get()?.unix_timestamp;
        require!(window_end > window_start, AftershockError::BadWindow);
        require!(window_start >= now - 60, AftershockError::TooLate);
        let f = &mut ctx.accounts.forecaster;
        let fc = &mut ctx.accounts.forecast;
        fc.forecaster = f.key();
        fc.id = f.next_id;
        fc.pool = pool;
        fc.window_start = window_start;
        fc.window_end = window_end;
        fc.min_magnitude_centi = min_magnitude_centi;
        fc.commitment = commitment;
        fc.committed_at = now;
        fc.status = ForecastStatus::Committed;
        fc.probability_bps = 0;
        fc.outcome = false;
        fc.brier_bps2 = 0;
        fc.evidence_hash = [0u8; 32];
        fc.resolved_at = 0;
        fc.bump = ctx.bumps.forecast;
        f.next_id = f.next_id.checked_add(1).unwrap();
        f.committed = f.committed.checked_add(1).unwrap();
        emit!(ForecastCommitted { forecaster: f.key(), id: fc.id, pool, window_start, window_end, commitment });
        Ok(())
    }

    /// Reveal + resolve after the window closed. `evidence_hash` is the hash
    /// of the CoinGecko candles used to decide the outcome (published off-chain).
    pub fn reveal(
        ctx: Context<Reveal>,
        probability_bps: u16,
        salt: [u8; 32],
        outcome: bool,
        evidence_hash: [u8; 32],
    ) -> Result<()> {
        let now = Clock::get()?.unix_timestamp;
        let fc = &mut ctx.accounts.forecast;
        require!(fc.status == ForecastStatus::Committed, AftershockError::AlreadyRevealed);
        require!(now >= fc.window_end, AftershockError::WindowOpen);
        require!(probability_bps <= MAX_BPS, AftershockError::BadProbability);
        let h = hashv(&[
            &fc.id.to_le_bytes(),
            fc.pool.as_ref(),
            &fc.window_start.to_le_bytes(),
            &fc.window_end.to_le_bytes(),
            &fc.min_magnitude_centi.to_le_bytes(),
            &probability_bps.to_le_bytes(),
            &salt,
        ]);
        require!(h.to_bytes() == fc.commitment, AftershockError::CommitmentMismatch);
        let o: i64 = if outcome { MAX_BPS as i64 } else { 0 };
        let d = probability_bps as i64 - o;
        let brier = (d * d) as u64; // in bps^2, i.e. Brier * 1e8
        fc.probability_bps = probability_bps;
        fc.outcome = outcome;
        fc.brier_bps2 = brier;
        fc.evidence_hash = evidence_hash;
        fc.resolved_at = now;
        fc.status = ForecastStatus::Resolved;
        let f = &mut ctx.accounts.forecaster;
        f.resolved = f.resolved.checked_add(1).unwrap();
        if outcome { f.hits = f.hits.checked_add(1).unwrap(); }
        f.brier_sum = f.brier_sum.checked_add(brier).unwrap();
        emit!(ForecastRevealed { forecaster: f.key(), id: fc.id, probability_bps, outcome, brier_bps2: brier });
        Ok(())
    }
}

#[derive(Accounts)]
pub struct InitForecaster<'info> {
    #[account(init, payer = authority, space = 8 + Forecaster::INIT_SPACE,
              seeds = [b"forecaster", authority.key().as_ref()], bump)]
    pub forecaster: Account<'info, Forecaster>,
    #[account(mut)]
    pub authority: Signer<'info>,
    pub system_program: Program<'info, System>,
}

#[derive(Accounts)]
pub struct Commit<'info> {
    #[account(mut, has_one = authority, seeds = [b"forecaster", authority.key().as_ref()], bump = forecaster.bump)]
    pub forecaster: Account<'info, Forecaster>,
    #[account(init, payer = authority, space = 8 + Forecast::INIT_SPACE,
              seeds = [b"forecast", forecaster.key().as_ref(), &forecaster.next_id.to_le_bytes()], bump)]
    pub forecast: Account<'info, Forecast>,
    #[account(mut)]
    pub authority: Signer<'info>,
    pub system_program: Program<'info, System>,
}

#[derive(Accounts)]
pub struct Reveal<'info> {
    #[account(mut, has_one = authority, seeds = [b"forecaster", authority.key().as_ref()], bump = forecaster.bump)]
    pub forecaster: Account<'info, Forecaster>,
    #[account(mut, has_one = forecaster,
              seeds = [b"forecast", forecaster.key().as_ref(), &forecast.id.to_le_bytes()], bump = forecast.bump)]
    pub forecast: Account<'info, Forecast>,
    pub authority: Signer<'info>,
}

#[account]
#[derive(InitSpace)]
pub struct Forecaster {
    pub authority: Pubkey,
    pub model_hash: [u8; 32],
    pub next_id: u64,
    pub committed: u64,
    pub resolved: u64,
    pub hits: u64,
    pub brier_sum: u64,
    pub bump: u8,
}

#[derive(AnchorSerialize, AnchorDeserialize, Clone, Copy, PartialEq, Eq, InitSpace)]
pub enum ForecastStatus { Committed, Resolved }

#[account]
#[derive(InitSpace)]
pub struct Forecast {
    pub forecaster: Pubkey,
    pub id: u64,
    pub pool: Pubkey,
    pub window_start: i64,
    pub window_end: i64,
    pub min_magnitude_centi: u16,
    pub commitment: [u8; 32],
    pub committed_at: i64,
    pub status: ForecastStatus,
    pub probability_bps: u16,
    pub outcome: bool,
    pub brier_bps2: u64,
    pub evidence_hash: [u8; 32],
    pub resolved_at: i64,
    pub bump: u8,
}

#[event]
pub struct ForecastCommitted { pub forecaster: Pubkey, pub id: u64, pub pool: Pubkey, pub window_start: i64, pub window_end: i64, pub commitment: [u8; 32] }

#[event]
pub struct ForecastRevealed { pub forecaster: Pubkey, pub id: u64, pub probability_bps: u16, pub outcome: bool, pub brier_bps2: u64 }

#[error_code]
pub enum AftershockError {
    #[msg("window_end must be after window_start")] BadWindow,
    #[msg("forecast must be sealed before its window starts")] TooLate,
    #[msg("forecast already revealed")] AlreadyRevealed,
    #[msg("window still open")] WindowOpen,
    #[msg("probability must be <= 10000 bps")] BadProbability,
    #[msg("reveal does not match the sealed commitment")] CommitmentMismatch,
}
