from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from mangum import Mangum

from app.constants_http import HTTP_STATUS_UNPROCESSABLE_ENTITY
from app.routes.generate import router as generate_router
from app.routes.generated import router as generated_router
from app.routes.templates import router as templates_router

APP_VERSION = "1.2.0"

app = FastAPI(
    title="SPA Generator API",
    description="Async PDF generation for Sales & Purchase Agreements (English/Arabic)",
    version=APP_VERSION,
)

# AWS Lambda handler
handler = Mangum(app)


@app.exception_handler(RequestValidationError)
async def validation_exception_handler(request: Request, exc: RequestValidationError):
    errors = []
    for err in exc.errors():
        loc = ".".join(str(part) for part in err.get("loc", []) if part != "body")
        msg = err.get("msg", "Invalid value")
        errors.append(f"{loc}: {msg}" if loc else msg)
    return JSONResponse(
        status_code=HTTP_STATUS_UNPROCESSABLE_ENTITY, content={"detail": errors}
    )


@app.get(
    "/health",
    summary="Health check",
    description="Simple liveness endpoint used for operational health checks.",
)
async def health_check():
    return {
        "status": "alive",
        "message": "Server is running!",
    }


app.include_router(generate_router)
app.include_router(templates_router)
app.include_router(generated_router)
