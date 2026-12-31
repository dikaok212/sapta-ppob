                entry_date, category_id, description, customer_amount,
                reference_number, notes,
            ),
        ).fetchone()

        provider_entry = conn.execute(
            """
            INSERT INTO provider_deposit_entries (
                provider_account_id, entry_date, entry_type, amount,
                description, reference_number, transaction_id, notes
            )
            VALUES (%s, %s, 'usage', %s, %s, %s, %s, %s)
            RETURNING id
            """,
            (
                account["id"], entry_date, provider_cost, description,
                reference_number, cash_transaction["id"], notes,
            ),
        ).fetchone()

    result = _dict(cash_transaction)
    result["provider_cost"] = provider_cost
    result["profit"] = customer_amount - provider_cost
    result["provider_entry_id"] = provider_entry["id"]
    result["provider_name"] = account["provider_name"]
    return result



