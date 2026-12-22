"""Model Fallback routes inherit the Factory Backend's Basic authentication."""
from fastapi import APIRouter, HTTPException
from ._models import EnrollmentRequest, Policy
from ._service import Service

router = APIRouter(tags=["model-fallback"])


def service():
    from sandbox.apps import get_coordinator
    return Service(get_coordinator())


def invoke(call):
    try:
        return call()
    except ValueError as exc:
        raise HTTPException(409, str(exc)) from None
    except (RuntimeError, TimeoutError) as exc:
        raise HTTPException(502, str(exc)) from None


@router.get("/api/model-fallback")
def get_policy():
    return service().store.get_fallback_policy()


@router.put("/api/model-fallback")
def put_policy(policy: Policy):
    return invoke(lambda: service().store.save_fallback_policy(policy))


@router.get("/api/sandboxes/{sandbox_id}/t3-threads")
def list_threads(sandbox_id: str):
    return invoke(lambda: service().discover(sandbox_id))


@router.post("/api/sandboxes/{sandbox_id}/t3-threads/{thread_id}")
def register_thread(sandbox_id: str, thread_id: str, request: EnrollmentRequest):
    return invoke(lambda: service().register(sandbox_id, thread_id, request))


@router.get("/api/apps/{app_id}/fallback")
def get_status(app_id: str):
    return invoke(lambda: service().status(app_id))


@router.put("/api/apps/{app_id}/fallback")
def apply_enrollment(app_id: str, request: EnrollmentRequest):
    return invoke(lambda: service().apply(app_id, request))


@router.delete("/api/apps/{app_id}/fallback")
def pause_enrollment(app_id: str):
    return invoke(lambda: service().apply(app_id, EnrollmentRequest(mode="off")))
