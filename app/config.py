"""Centralized application configuration, campus geography, and scoring weights."""

from dataclasses import dataclass
from functools import lru_cache

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict

from app.models.enums import CampusLocation, ItemCategory


@dataclass(frozen=True)
class CampusPlace:
    """Coordinate and staffing metadata for a campus location."""

    name: CampusLocation
    latitude: float
    longitude: float
    is_staffed_pickup: bool
    desk_label: str


CAMPUS_LOCATIONS: dict[CampusLocation, CampusPlace] = {
    CampusLocation.MAIN_GATE: CampusPlace(
        name=CampusLocation.MAIN_GATE,
        latitude=12.9716,
        longitude=77.5946,
        is_staffed_pickup=True,
        desk_label="Main Gate Reception & Guard Post",
    ),
    CampusLocation.LIBRARY: CampusPlace(
        name=CampusLocation.LIBRARY,
        latitude=12.9724,
        longitude=77.5955,
        is_staffed_pickup=True,
        desk_label="Central Library Circulation Desk",
    ),
    CampusLocation.CANTEEN: CampusPlace(
        name=CampusLocation.CANTEEN,
        latitude=12.9729,
        longitude=77.5949,
        is_staffed_pickup=False,
        desk_label="Canteen Counter",
    ),
    CampusLocation.AUDITORIUM: CampusPlace(
        name=CampusLocation.AUDITORIUM,
        latitude=12.9732,
        longitude=77.5961,
        is_staffed_pickup=False,
        desk_label="Auditorium Foyer",
    ),
    CampusLocation.ADMIN_BLOCK: CampusPlace(
        name=CampusLocation.ADMIN_BLOCK,
        latitude=12.9721,
        longitude=77.5951,
        is_staffed_pickup=True,
        desk_label="Admin Block Student Helpdesk",
    ),
    CampusLocation.COMPUTER_LAB: CampusPlace(
        name=CampusLocation.COMPUTER_LAB,
        latitude=12.9727,
        longitude=77.5964,
        is_staffed_pickup=False,
        desk_label="Computer Lab Entrance",
    ),
    CampusLocation.SPORTS_GROUND: CampusPlace(
        name=CampusLocation.SPORTS_GROUND,
        latitude=12.9738,
        longitude=77.5938,
        is_staffed_pickup=False,
        desk_label="Sports Ground Pavilion",
    ),
    CampusLocation.HOSTEL_BLOCK_A: CampusPlace(
        name=CampusLocation.HOSTEL_BLOCK_A,
        latitude=12.9742,
        longitude=77.5958,
        is_staffed_pickup=False,
        desk_label="Hostel Block A Warden Office",
    ),
    CampusLocation.HOSTEL_BLOCK_B: CampusPlace(
        name=CampusLocation.HOSTEL_BLOCK_B,
        latitude=12.9746,
        longitude=77.5965,
        is_staffed_pickup=False,
        desk_label="Hostel Block B Warden Office",
    ),
    CampusLocation.PARKING_AREA: CampusPlace(
        name=CampusLocation.PARKING_AREA,
        latitude=12.9712,
        longitude=77.5941,
        is_staffed_pickup=False,
        desk_label="Parking Area Booth",
    ),
    CampusLocation.SECURITY_DESK: CampusPlace(
        name=CampusLocation.SECURITY_DESK,
        latitude=12.9718,
        longitude=77.5948,
        is_staffed_pickup=True,
        desk_label="Central Campus Security Desk (24/7)",
    ),
}

# Compatible categories allowed during cheap pre-filtering
COMPATIBLE_CATEGORIES: dict[ItemCategory, frozenset[ItemCategory]] = {
    ItemCategory.ID_CARD: frozenset({ItemCategory.ID_CARD, ItemCategory.WALLET_PURSE}),
    ItemCategory.ELECTRONICS: frozenset({ItemCategory.ELECTRONICS, ItemCategory.ACCESSORIES}),
    ItemCategory.WALLET_PURSE: frozenset(
        {ItemCategory.WALLET_PURSE, ItemCategory.ID_CARD, ItemCategory.BAGS}
    ),
    ItemCategory.BOOKS_NOTES: frozenset({ItemCategory.BOOKS_NOTES, ItemCategory.BAGS}),
    ItemCategory.BAGS: frozenset({ItemCategory.BAGS, ItemCategory.WALLET_PURSE}),
    ItemCategory.KEYS: frozenset({ItemCategory.KEYS, ItemCategory.ACCESSORIES}),
    ItemCategory.BOTTLES: frozenset({ItemCategory.BOTTLES, ItemCategory.OTHER}),
    ItemCategory.ACCESSORIES: frozenset(
        {ItemCategory.ACCESSORIES, ItemCategory.ELECTRONICS, ItemCategory.KEYS}
    ),
    ItemCategory.OTHER: frozenset({ItemCategory.OTHER, ItemCategory.BOTTLES, ItemCategory.BAGS}),
}

# Weighted matching configuration (must sum to 1.0)
MATCH_WEIGHTS: dict[str, float] = {
    "embedding_similarity": 0.45,
    "attribute_overlap": 0.30,
    "time_proximity": 0.15,
    "location_proximity": 0.10,
}

MATCH_SCORE_THRESHOLD: float = 0.45
MATCH_TIMEOUT_SECONDS: float = 5.0
MAX_TIME_WINDOW_DAYS: int = 14
LOST_TIME_TOLERANCE_MINUTES: int = 30
MAX_CAMPUS_DISTANCE_METERS: float = 2000.0
VERIFICATION_CONFIDENCE_THRESHOLD: float = 0.70
MAX_CLAIM_ATTEMPTS: int = 3
MAX_UPLOAD_BYTES: int = 5 * 1024 * 1024
MAX_IMAGE_PIXELS: int = 25_000_000
PUBLIC_IMAGE_MAX_DIM: int = 1024
RATE_LIMIT_REPORTS_PER_MINUTE: int = 20
RATE_LIMIT_CLAIMS_PER_MINUTE: int = 15
RATE_LIMIT_DESK_PER_MINUTE: int = 10
DEFAULT_PAGE_SIZE: int = 12
MAX_PAGE_SIZE: int = 50
SESSION_COOKIE_NAME: str = "lfd_session"
CSRF_COOKIE_NAME: str = "lfd_csrf"


class Settings(BaseSettings):
    """Runtime configuration loaded from environment variables."""

    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    app_env: str = Field(default="development")
    port: int = Field(default=8080, ge=1, le=65535)
    log_level: str = Field(default="INFO")
    storage_backend: str = Field(default="memory")
    allowed_origins: str = Field(default="http://localhost:8080,http://127.0.0.1:8080")

    use_vertex_ai: bool = Field(default=True)
    google_cloud_project: str = Field(default="")
    google_cloud_location: str = Field(default="asia-south1")
    gemini_api_key: str = Field(default="")
    gemini_model: str = Field(default="gemini-2.5-flash")
    embedding_model: str = Field(default="gemini-embedding-001")

    firestore_database: str = Field(default="(default)")
    gcs_bucket_name: str = Field(default="")
    signed_url_ttl_seconds: int = Field(default=300, ge=30, le=3600)

    token_pepper: str = Field(default="dev-only-pepper-change-in-production")
    staff_passcode: str = Field(default="dev-staff-passcode")

    @property
    def cors_origins(self) -> list[str]:
        """Parse comma-separated CORS origins into a clean list."""
        return [origin.strip() for origin in self.allowed_origins.split(",") if origin.strip()]

    @property
    def is_production(self) -> bool:
        """Return True when running in production environment."""
        return self.app_env.lower() == "production"


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    """Return cached application settings instance."""
    return Settings()
