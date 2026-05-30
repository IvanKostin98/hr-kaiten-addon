"""
Kaiten API integration service for space and board management
"""
import requests
from typing import Optional, Dict, List
import logging
from services.auth_manager import AuthManager

logger = logging.getLogger(__name__)

class KaitenApiService:
    """Service for interacting with Kaiten API"""
    
    def __init__(self, auth_manager: AuthManager):
        self.auth_manager = auth_manager
        self.base_url = None  # Will be set from context
        
    def set_base_url(self, kaiten_domain: str):
        """Set Kaiten API base URL from domain"""
        self.base_url = f"https://{kaiten_domain}/api/latest"
        
    def get_spaces(self) -> List[Dict]:
        """
        Get all spaces accessible to the current user
        
        Returns:
            List of space objects with id, name, etc.
        """
        if not self.base_url:
            logger.error("❌ Kaiten base URL not set")
            return []
            
        try:
            headers = self.auth_manager.get_api_headers()
            response = requests.get(
                f"{self.base_url}/spaces",
                headers=headers
            )
            response.raise_for_status()
            
            spaces = response.json()
            logger.info(f"✅ Retrieved {len(spaces)} spaces from Kaiten API")
            return spaces
            
        except Exception as e:
            logger.error(f"❌ Error fetching spaces from Kaiten API: {e}")
            return []
    
    def get_space_boards(self, space_id: int) -> List[Dict]:
        """
        Get all boards in a specific space
        
        Args:
            space_id: Space ID to get boards for
            
        Returns:
            List of board objects with id, name, etc.
        """
        if not self.base_url:
            logger.error("❌ Kaiten base URL not set")
            return []
            
        try:
            headers = self.auth_manager.get_api_headers()
            response = requests.get(
                f"{self.base_url}/spaces/{space_id}/boards",
                headers=headers
            )
            response.raise_for_status()
            
            boards = response.json()
            logger.info(f"✅ Retrieved {len(boards)} boards from space {space_id}")
            return boards
            
        except Exception as e:
            logger.error(f"❌ Error fetching boards from space {space_id}: {e}")
            return []
    
    def get_board_details(self, board_id: int) -> Optional[Dict]:
        """
        Get detailed information about a specific board
        
        Args:
            board_id: Board ID to get details for
            
        Returns:
            Board object with full details or None if not found
        """
        if not self.base_url:
            logger.error("❌ Kaiten base URL not set")
            return None
            
        try:
            headers = self.auth_manager.get_api_headers()
            response = requests.get(
                f"{self.base_url}/boards/{board_id}",
                headers=headers
            )
            response.raise_for_status()
            
            board = response.json()
            logger.info(f"✅ Retrieved board details for board {board_id}")
            return board
            
        except Exception as e:
            logger.error(f"❌ Error fetching board details for {board_id}: {e}")
            return None
    
    def find_space_by_board_id(self, board_id: int) -> Optional[Dict]:
        """
        Find which space contains a specific board
        
        Args:
            board_id: Board ID to search for
            
        Returns:
            Space object containing the board, or None if not found
        """
        # First, get board details to see if it contains space_id
        board_details = self.get_board_details(board_id)
        if board_details and 'space_id' in board_details:
            space_id = board_details['space_id']
            logger.info(f"✅ Found space_id {space_id} for board {board_id} directly")
            
            # Get space details
            try:
                headers = self.auth_manager.get_api_headers()
                response = requests.get(
                    f"{self.base_url}/spaces/{space_id}",
                    headers=headers
                )
                response.raise_for_status()
                return response.json()
            except Exception as e:
                logger.error(f"❌ Error fetching space {space_id} details: {e}")
        
        # Fallback: search through all spaces
        logger.info(f"🔍 Searching for board {board_id} across all spaces...")
        spaces = self.get_spaces()
        
        for space in spaces:
            space_id = space.get('id')
            boards = self.get_space_boards(space_id)
            
            for board in boards:
                if board.get('id') == board_id:
                    logger.info(f"✅ Found board {board_id} in space {space_id}")
                    return space
        
        logger.warning(f"⚠️ Board {board_id} not found in any accessible space")
        return None
    
    def get_spaces_with_boards(self) -> List[Dict]:
        """
        Получить все пространства с досками для настроек плагина.
        Делает запрос к https://kaiten_domain/api/latest/spaces и извлекает
        только нужные поля согласно ТЗ: space_id, board_id, названия.
        
        Returns:
            List[Dict]: Список пространств с досками в формате:
            [
                {
                    'id': space_id,
                    'name': space_name,
                    'boards': [
                        {'id': board_id, 'name': board_name, ...}, 
                        ...
                    ]
                },
                ...
            ]
        """
        if not self.base_url:
            logger.error("❌ Kaiten base URL not set")
            return []
            
        try:
            headers = self.auth_manager.get_api_headers()
            
            logger.info(f"🔍 Запрашиваем пространства с досками: {self.base_url}/spaces")
            response = requests.get(
                f"{self.base_url}/spaces",
                headers=headers,
                timeout=30  # 30 секунд для большого JSON
            )
            response.raise_for_status()
            
            spaces_data = response.json()
            logger.info(f"✅ Получено {len(spaces_data)} пространств из Kaiten API")
            
            # Фильтруем только нужные данные согласно ТЗ
            filtered_spaces = []
            total_boards = 0
            
            for space in spaces_data:
                space_id = space.get('id')
                space_name = space.get('name', f'Пространство {space_id}')
                boards = space.get('boards', [])
                
                # Фильтруем активные доски
                active_boards = []
                for board in boards:
                    if not board.get('archived', False):  # Исключаем архивные
                        active_boards.append({
                            'id': board.get('id'),
                            'name': board.get('name', f'Доска {board.get("id")}'),
                            'space_id': space_id  # Добавляем space_id для удобства
                        })
                        total_boards += 1
                
                if active_boards:  # Добавляем только пространства с активными досками
                    filtered_spaces.append({
                        'id': space_id,
                        'name': space_name,
                        'boards': active_boards
                    })
            
            logger.info(f"🎯 Отфильтровано {len(filtered_spaces)} пространств с {total_boards} активными досками")
            return filtered_spaces
            
        except requests.exceptions.Timeout:
            logger.error("❌ Timeout при запросе пространств к Kaiten API")
            return []
        except Exception as e:
            logger.error(f"❌ Ошибка загрузки пространств с досками: {e}")
            return []
    
    def update_card_description(self, card_id: int, description: str) -> bool:
        """
        Обновить описание карточки в Kaiten
        
        Args:
            card_id: ID карточки в Kaiten
            description: Новое описание (markdown format)
            
        Returns:
            True если обновление успешно, False если ошибка
        """
        if not self.base_url:
            logger.error("❌ Kaiten base URL not set")
            return False
            
        try:
            headers = self.auth_manager.get_api_headers()
            headers['Content-Type'] = 'application/json'
            
            # Используем /api/v1 вместо /api/latest для PATCH карточек
            # (согласно примеру из задания)
            api_url = self.base_url.replace('/api/latest', '/api/v1')
            
            payload = {
                "description": description,
                "description_filled": True
            }
            
            logger.info(f"🔄 Обновление описания карточки {card_id} в Kaiten...")
            response = requests.patch(
                f"{api_url}/cards/{card_id}",
                headers=headers,
                json=payload,
                timeout=30
            )
            response.raise_for_status()
            
            logger.info(f"✅ Описание карточки {card_id} успешно обновлено")
            return True
            
        except requests.exceptions.Timeout:
            logger.error(f"❌ Timeout при обновлении карточки {card_id}")
            return False
        except requests.exceptions.HTTPError as e:
            logger.error(f"❌ HTTP ошибка при обновлении карточки {card_id}: {e.response.status_code} - {e.response.text}")
            return False
        except Exception as e:
            logger.error(f"❌ Ошибка обновления описания карточки {card_id}: {e}")
            return False

    def add_card_tag(self, card_id: int, tag_name: str) -> bool:
        """
        Присвоить карточке метку (тег) по имени. Если метки с таким именем нет,
        Kaiten создаёт её и привязывает к карточке.
        API: POST /api/v1/cards/{card_id}/tags, body: {"name": tag_name}
        """
        if not self.base_url:
            logger.error("Kaiten base URL not set")
            return False
        if not (tag_name and str(tag_name).strip()):
            logger.warning("add_card_tag: пустое имя тега, пропуск")
            return False
        try:
            headers = self.auth_manager.get_api_headers()
            headers["Content-Type"] = "application/json"
            api_url = self.base_url.replace("/api/latest", "/api/v1")
            payload = {"name": str(tag_name).strip()}
            response = requests.post(
                f"{api_url}/cards/{card_id}/tags",
                headers=headers,
                json=payload,
                timeout=30,
            )
            response.raise_for_status()
            logger.info("Метка '%s' присвоена карточке %s", tag_name, card_id)
            return True
        except requests.exceptions.Timeout:
            logger.error("Timeout при добавлении тега к карточке %s", card_id)
            return False
        except requests.exceptions.HTTPError as e:
            logger.error(
                "HTTP ошибка при добавлении тега к карточке %s: %s - %s",
                card_id,
                getattr(e.response, "status_code", None),
                getattr(e.response, "text", "")[:200],
            )
            return False
        except Exception as e:
            logger.error("Ошибка добавления тега к карточке %s: %s", card_id, e)
            return False