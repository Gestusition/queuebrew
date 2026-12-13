"""Single-station steady-state calculation, separate from the trained wait model."""

from auth import require_admin
from fastapi import APIRouter, Depends
from observations import limit_heavy_read
from pydantic import BaseModel, ConfigDict, Field

router = APIRouter()


class AnalyticalInput(BaseModel):
    model_config = ConfigDict(extra="forbid", allow_inf_nan=False)

    arrivalsPerHour: float = Field(ge=0, le=100_000, strict=True)
    serviceSeconds: float = Field(ge=1, le=3600, strict=True)
    servers: int = Field(ge=1, le=20, strict=True)
    targetWaitMinutes: float = Field(default=5, gt=0, le=180, strict=True)


def erlang_c(arrivals: float, service_rate: float, servers: int) -> dict:
    capacity = servers * service_rate
    utilization = arrivals / capacity
    waiting_probability = None
    queue_minutes = None
    if arrivals < capacity:
        offered_load = arrivals / service_rate
        # Erlang B recurrence avoids taking powers or factorials for the normalization.
        blocked = 1.0
        for staff in range(1, servers + 1):
            carried = offered_load * blocked
            blocked = carried / (staff + carried)
        waiting_probability = blocked / (1 - utilization + utilization * blocked)
        queue_minutes = 60 * waiting_probability / (capacity - arrivals)
    return {
        "capacityPerHour": capacity,
        "utilization": utilization,
        "probabilityOfWaiting": waiting_probability,
        "waitMinutes": queue_minutes,
        "stable": arrivals < capacity,
    }


def evaluate(payload: AnalyticalInput) -> dict:
    rate = 3600 / payload.serviceSeconds
    selected = erlang_c(payload.arrivalsPerHour, rate, payload.servers)
    for servers in range(1, 21):
        result = erlang_c(payload.arrivalsPerHour, rate, servers)
        wait = result["waitMinutes"]
        if wait is not None and wait <= payload.targetWaitMinutes:
            return {"selected": selected, "suggestedServers": servers}
    return {"selected": selected, "suggestedServers": None}


@router.post("/api/admin/analytical-what-if", dependencies=[Depends(limit_heavy_read)])
def analytical_what_if(payload: AnalyticalInput, _: dict = Depends(require_admin)):
    return evaluate(payload)
