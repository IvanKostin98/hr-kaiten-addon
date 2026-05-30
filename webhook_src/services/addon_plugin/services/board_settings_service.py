"""
Board Settings Service for managing board-specific questionnaire configurations
"""
from typing import Optional
from sqlalchemy.orm import Session
from models.database import BoardSettings
from models.queries import BoardSettingsQueries
import logging

logger = logging.getLogger(__name__)

class BoardSettingsService:
    """
    Service for managing board-specific settings
    
    Uses Dependency Injection for database session management.
    """
    
    def __init__(self, db: Session):
        """
        Initialize service with database session
        
        Args:
            db: SQLAlchemy session (injected via FastAPI Depends)
        """
        self.db = db
    
    def get_questionnaire_for_board(self, board_id: int) -> Optional[int]:
        """
        Get the questionnaire ID configured for a specific board
        
        Args:
            board_id: Kaiten board ID
            
        Returns:
            Questionnaire ID if configured, None otherwise
        """
        try:
            board_setting = BoardSettingsQueries.get_by_board_id(self.db, board_id)
            
            if board_setting:
                logger.info(f"Found questionnaire {board_setting.questionnaire_id} for board {board_id}")
                return board_setting.questionnaire_id
            else:
                logger.info(f"No questionnaire configured for board {board_id}")
                return None
                
        except Exception as e:
            logger.error(f"❌ Error getting questionnaire for board {board_id}: {e}")
            return None
    
    def set_questionnaire_for_board(self, board_id: int, questionnaire_id: int) -> bool:
        """
        Set/update the questionnaire for a specific board
        
        Args:
            board_id: Kaiten board ID
            questionnaire_id: Questionnaire ID to assign
            
        Returns:
            True if successful, False otherwise
        """
        try:
            existing_setting = BoardSettingsQueries.get_by_board_id(self.db, board_id)
            
            if existing_setting:
                existing_setting.questionnaire_id = questionnaire_id
                logger.info(f"Updated questionnaire for board {board_id} to {questionnaire_id}")
            else:
                new_setting = BoardSettings(
                    board_id=board_id,
                    questionnaire_id=questionnaire_id
                )
                self.db.add(new_setting)
                logger.info(f"Created new board setting: board {board_id} -> questionnaire {questionnaire_id}")
            
            self.db.commit()
            return True
            
        except Exception as e:
            logger.error(f"Error setting questionnaire for board {board_id}: {e}")
            self.db.rollback()
            return False
    
    def get_all_board_settings(self) -> list:
        """Get all board settings"""
        try:
            settings = BoardSettingsQueries.get_all_active(self.db)
            return [
                {
                    'board_id': setting.board_id,
                    'questionnaire_id': setting.questionnaire_id,
                    'created_at': setting.created_at,
                    'updated_at': setting.updated_at
                }
                for setting in settings
            ]
        except Exception as e:
            logger.error(f"Error getting all board settings: {e}")
            return []
    
    def remove_board_setting(self, board_id: int) -> bool:
        """Remove board setting"""
        try:
            setting = BoardSettingsQueries.get_by_board_id(self.db, board_id)
            
            if setting:
                self.db.delete(setting)
                self.db.commit()
                logger.info(f"Removed board setting for board {board_id}")
                return True
            else:
                logger.warning(f"No setting found for board {board_id}")
                return False
                
        except Exception as e:
            logger.error(f"Error removing board setting for {board_id}: {e}")
            self.db.rollback()
            return False
    
    def close(self):
        """Close the database session"""
        if self.session:
            self.session.close()