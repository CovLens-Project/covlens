"""Bearer scheme for the OpenAPI document. Token checking and require_role belong to A-04."""

from fastapi.security import HTTPBearer

# auto_error=False: the scheme is declared for the contract; rejecting tokens is A-04's job.
bearer_scheme = HTTPBearer(auto_error=False, bearerFormat="JWT")
