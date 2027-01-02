"""FastAPI application factory."""

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app.core.auth import TokenVerifier, jwks_resolver
from app.core.config import Settings, get_settings
from app.core.logging import configure_logging, get_logger
from app.core.middleware import RequestContextMiddleware
from app.routes import (
    account_links,
    application_drafts,
    audit,
    death,
    delays,
    determinations,
    ead_applications,
    health,
    hearings,
    information_requests,
    ltss_applications,
    magi_applications,
    managed_care_plans,
    me,
    medicare_number,
    msp_applications,
    one_application,
    online_applications,
    organizations,
    people,
    person_facts,
    reports,
    representatives,
    residences,
    sex_at_birth,
    snap_answers,
    snap_applications,
    snap_applications_v2,
    snap_history,
    snap_nac,
    snap_restoration,
    tasks,
    worker_activity,
)
from app.routes.errors import add_error_handlers

DEMO_MODE = (
    "**DEMO MODE: it decides with policy figures that nobody has reviewed. Never use a decision "
    "or a notice for a real household.** "
)


def create_app(settings: Settings | None = None) -> FastAPI:
    settings = settings or get_settings()
    configure_logging(settings.log_level, settings.log_json)
    app = FastAPI(
        title="ri-eligibility API",
        version="0.1.0",
        description=(
            f"{DEMO_MODE if settings.demo_mode else ''}Open-source eligibility & enrollment API. "
            "Not an official State of Rhode Island product."
        ),
        docs_url=None if settings.is_production else "/docs",
        redoc_url=None,
        openapi_url=None if settings.is_production else "/openapi.json",
    )
    app.add_middleware(RequestContextMiddleware)
    if settings.cors_origins:
        app.add_middleware(
            CORSMiddleware,
            allow_origins=settings.cors_origins,
            # Bearer tokens only: no cookie or other credential ever authorizes a request.
            allow_credentials=False,
            allow_methods=["GET", "POST", "PUT", "PATCH", "DELETE"],
            allow_headers=[
                "Authorization",
                "Content-Type",
                "X-Request-ID",
                "X-Purpose-Of-Use",
                "X-Access-Reason",
            ],
        )
    app.state.token_verifier = TokenVerifier(
        settings.oidc_issuer,
        settings.oidc_audience,
        jwks_resolver(settings.oidc_jwks_url),
        settings.oidc_second_factor_methods,
    )
    app.include_router(health.router)
    app.include_router(me.router)
    app.include_router(account_links.mine)
    app.include_router(account_links.staff)
    app.include_router(application_drafts.router)
    app.include_router(audit.router)
    app.include_router(delays.applications)
    app.include_router(delays.hearings)
    app.include_router(determinations.router)
    app.include_router(ead_applications.router)
    app.include_router(hearings.router)
    app.include_router(information_requests.router)
    app.include_router(ltss_applications.router)
    app.include_router(magi_applications.router)
    app.include_router(msp_applications.router)
    app.include_router(one_application.router)
    app.include_router(online_applications.router)
    app.include_router(organizations.router)
    app.include_router(people.router)
    app.include_router(representatives.router)
    app.include_router(death.router)
    app.include_router(medicare_number.router)
    app.include_router(person_facts.router)
    app.include_router(residences.router)
    app.include_router(sex_at_birth.router)
    app.include_router(managed_care_plans.router)
    app.include_router(snap_applications.router)
    app.include_router(snap_applications_v2.router)
    app.include_router(snap_answers.router)
    app.include_router(snap_nac.router)
    app.include_router(snap_history.router)
    app.include_router(snap_restoration.router)
    app.include_router(tasks.router)
    app.include_router(worker_activity.router)
    app.include_router(reports.router)
    add_error_handlers(app)
    get_logger(__name__).info(
        "app_started", environment=settings.environment.value, demo_mode=settings.demo_mode
    )
    return app
