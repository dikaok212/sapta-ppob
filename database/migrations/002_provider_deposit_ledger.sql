-- SAPTA PPOB - Database Migration V2
-- Provider deposit ledger (Mitra Shopee and future PPOB providers)
-- Run this SQL once in Neon after confirming schema V1 is installed.

BEGIN;

CREATE TABLE IF NOT EXISTS provider_accounts (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    provider_name VARCHAR(120) NOT NULL UNIQUE,
    is_active BOOLEAN NOT NULL DEFAULT TRUE,
    notes TEXT,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    CONSTRAINT provider_accounts_name_not_blank
        CHECK (length(trim(provider_name)) > 0)
);

CREATE TABLE IF NOT EXISTS provider_deposit_entries (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    provider_account_id UUID NOT NULL
        REFERENCES provider_accounts(id) ON DELETE RESTRICT,
    entry_date DATE NOT NULL,
    entry_type VARCHAR(20) NOT NULL,
    amount NUMERIC(18, 2) NOT NULL,
    description VARCHAR(500) NOT NULL,
    reference_number VARCHAR(150),
    cash_transaction_id UUID UNIQUE
        REFERENCES transactions(id) ON DELETE RESTRICT,
    notes TEXT,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),

    CONSTRAINT provider_deposit_entries_type_check
        CHECK (entry_type IN (
            'opening',
            'deposit',
            'usage',
            'adjustment_in',
            'adjustment_out',
            'refund'
        )),
    CONSTRAINT provider_deposit_entries_amount_check
        CHECK (amount > 0),
    CONSTRAINT provider_deposit_entries_description_check
        CHECK (length(trim(description)) > 0),
    CONSTRAINT provider_deposit_entries_cash_link_check
        CHECK (
            (entry_type = 'deposit' AND cash_transaction_id IS NOT NULL)
            OR
            (entry_type <> 'deposit' AND cash_transaction_id IS NULL)
        )
);

CREATE INDEX IF NOT EXISTS idx_provider_entries_account_date
    ON provider_deposit_entries(provider_account_id, entry_date DESC, created_at DESC);

CREATE INDEX IF NOT EXISTS idx_provider_entries_type
    ON provider_deposit_entries(entry_type);

CREATE OR REPLACE VIEW v_provider_deposit_balances AS
SELECT
    pa.id AS provider_account_id,
    pa.provider_name,
    pa.is_active,
    pa.notes AS account_notes,
    COALESCE(
        SUM(
            CASE
                WHEN pde.entry_type IN ('opening', 'deposit', 'adjustment_in', 'refund')
                    THEN pde.amount
                WHEN pde.entry_type IN ('usage', 'adjustment_out')
                    THEN -pde.amount
                ELSE 0
            END
        ),
        0
    )::NUMERIC(18, 2) AS current_balance,
    COUNT(pde.id)::INTEGER AS entry_count
FROM provider_accounts pa
LEFT JOIN provider_deposit_entries pde
    ON pde.provider_account_id = pa.id
GROUP BY pa.id, pa.provider_name, pa.is_active, pa.notes;

-- Seed the provider currently used by the PPOB unit.
INSERT INTO provider_accounts (provider_name, notes)
VALUES ('Mitra Shopee', 'Akun deposit PPOB utama')
ON CONFLICT (provider_name) DO NOTHING;

COMMIT;
