"""Frontend routes for SAPTA PPOB PWA."""
from flask import Blueprint, current_app, make_response, render_template, send_from_directory

frontend_bp = Blueprint("frontend", __name__)

@frontend_bp.get("/")
def home():
    return render_template("index.html")

@frontend_bp.get("/manifest.webmanifest")
def manifest():
    response = make_response(send_from_directory(current_app.static_folder, "manifest.webmanifest"))
    response.headers["Content-Type"] = "application/manifest+json; charset=utf-8"
    response.headers["Cache-Control"] = "no-cache"
    return response

@frontend_bp.get("/sw.js")
def service_worker():
    response = make_response(send_from_directory(current_app.static_folder, "sw.js"))
    response.headers["Content-Type"] = "application/javascript; charset=utf-8"
    response.headers["Service-Worker-Allowed"] = "/"
    response.headers["Cache-Control"] = "no-cache"
    return response
