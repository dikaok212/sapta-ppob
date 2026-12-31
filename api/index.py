@app.errorhandler(405)
def method_not_allowed(error):
    return failure("Metode permintaan tidak diizinkan.", 405)


@app.errorhandler(413)
def request_too_large(error):
    return failure("Ukuran data terlalu besar.", 413)


@app.errorhandler(500)
def internal_error(error):
    app.logger.exception("Internal server error.")
    return failure("Terjadi kesalahan pada server.", 500)


# ============================================================
# VERCEL ENTRY POINT / LOCAL DEVELOPMENT
# ============================================================

if __name__ == "__main__":
    app.run(
        host="127.0.0.1",
        port=7009,
        debug=False
    )



