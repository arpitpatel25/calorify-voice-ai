"""
AWS Lambda handler — wraps the FastAPI app with Mangum for API Gateway.
"""

from __future__ import annotations

from mangum import Mangum

from calorify.app.server import app

handler = Mangum(app, lifespan="off")
