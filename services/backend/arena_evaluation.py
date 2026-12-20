from functools import lru_cache

from auth import require_admin
from evaluation_data import read_evaluation
from fastapi import APIRouter, Depends, HTTPException
from observations import limit_heavy_read

router = APIRouter()
load_evaluation = lru_cache(maxsize=1)(read_evaluation)


@router.get("/api/admin/ie-evaluation", dependencies=[Depends(limit_heavy_read)])
def ie_evaluation(_: dict = Depends(require_admin)):
    try:
        return load_evaluation()
    except (OSError, ValueError) as error:
        raise HTTPException(status_code=503, detail="The supplied evaluation is unavailable") from error
