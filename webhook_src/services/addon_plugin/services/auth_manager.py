"""
Simple Auth Manager for Kaiten API integration
"""
from typing import Optional, Dict
from core.logging_config import get_logger

log = get_logger(__name__)

class AuthManager:
    """Simple auth manager for Kaiten API requests"""
    
    def __init__(self):
        self.user_token: Optional[str] = None
        
    def set_user_token(self, token: str):
        """Set user token for API requests"""
        self.user_token = token
        
    def get_api_headers(self) -> Dict[str, str]:
        """Get headers for Kaiten API requests"""
        if not self.user_token:
            raise ValueError("User token not set")
            
        return {
            "Authorization": f"Bearer {self.user_token}",
            "Content-Type": "application/json"
        }

def get_auth_manager() -> AuthManager:
    """Dependency function for FastAPI"""
    return AuthManager()