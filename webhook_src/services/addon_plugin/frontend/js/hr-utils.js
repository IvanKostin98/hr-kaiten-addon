/**
 * HR Addon Utils - Вспомогательные функции для popup окон
 * Этот файл НЕ выполняет Addon.initialize() - только предоставляет утилиты
 */

/**
 * Утилитарные функции для работы с токенами
 * Используются компонентами аддона
 */
window.HRAddonUtils = {
  
/**
 * Получение API URL из конфигурации
 */
getApiUrl: () => {
    // Динамически определяем API URL на основе текущего домена
    const protocol = window.location.protocol; // http: или https:
    const hostname = window.location.hostname; // hr-addon.example.com или localhost
    const port = window.location.port; // 1111 для разработки, пустой для продакшена
    
    if (hostname === 'localhost' || hostname === '127.0.0.1') {
        // Режим разработки
        return `${protocol}//${hostname}:1111/api`;
    } else {
        // Продакшен режим - используем тот же домен без порта
        return `${protocol}//${hostname}/api`;
    }
},  /**
   * Проверка статуса токена из LocalStorage
   */
  checkTokenStatus: async (context) => {
    console.log('🔍 === ПРОВЕРКА СТАТУСА ТОКЕНА ===');
    
    try {
      console.log('📖 Читаем данные из Kaiten SDK userData...');
      const tokenData = await context.getData('user', 'private', 'hrTokenData');
      
      console.log('📋 Полученные данные:', tokenData);
      console.log('📋 Тип данных:', typeof tokenData);
      console.log('📋 Есть ли encrypted_token:', !!(tokenData && tokenData.encrypted_token));
      
      if (tokenData && tokenData.encrypted_token) {
        console.log('✅ Токен найден в хранилище');
        console.log('🔐 encrypted_token длина:', tokenData.encrypted_token.length);
      } else {
        console.log('❌ Токен НЕ найден в хранилище');
        if (tokenData) {
          console.log('📋 Структура tokenData:', Object.keys(tokenData));
        }
      }
      
      return {
        hasToken: !!(tokenData && tokenData.encrypted_token),
        tokenData: tokenData
      };
    } catch (error) {
      console.error('❌ Ошибка при проверке токена:', error);
      console.log('📋 Ошибка:', error.message);
      console.log('📋 Stack:', error.stack);
      
      return {
        hasToken: false,
        tokenData: null
      };
    }
  },

  /**
   * Сохранение токена в LocalStorage через Kaiten SDK
   */
  saveTokenToStorage: async (context, tokenData) => {
    console.log('💾 === СОХРАНЕНИЕ ТОКЕНА ===');
    console.log('📋 Данные для сохранения:', tokenData);
    console.log('📋 Тип данных:', typeof tokenData);
    
    if (tokenData && tokenData.encrypted_token) {
      console.log('🔐 encrypted_token длина:', tokenData.encrypted_token.length);
      console.log('🔐 encrypted_token начало:', tokenData.encrypted_token.substring(0, 20) + '...');
    }
    
    try {
      await context.setData('user', 'private', 'hrTokenData', tokenData);
      console.log('✅ Токен передан в setData()');
      
      // КРИТИЧНО: Проверяем что данные РЕАЛЬНО сохранились с ретраями
      let retries = 0;
      let savedData = null;
      while (retries < 10) {
        await new Promise(resolve => setTimeout(resolve, 200));
        savedData = await context.getData('user', 'private', 'hrTokenData');
        if (savedData && savedData.encrypted_token) {
          console.log(`✅ Токен подтверждён в userData после ${retries + 1} попыток`);
          break;
        }
        retries++;
        console.log(`⏳ Попытка ${retries}/10: данные ещё не синхронизированы...`);
      }
      
      if (!savedData || !savedData.encrypted_token) {
        console.error('❌ Токен НЕ подтверждается в хранилище после 10 попыток!');
        return false;
      }
      
      return true;
    } catch (error) {
      console.error('❌ Ошибка сохранения токена:', error);
      console.log('📋 Ошибка:', error.message);
      console.log('📋 Stack:', error.stack);
      return false;
    }
  },

  /**
   * Удаление токена из LocalStorage
   */
  removeTokenFromStorage: async (context) => {
    try {
      await context.setData('user', 'private', 'hrTokenData', null);
      console.log('🗑️ Токен удален из LocalStorage');
      return true;
    } catch (error) {
      console.error('❌ Ошибка удаления токена:', error);
      return false;
    }
  },

  /**
   * Получение информации о пользователе из контекста Kaiten
   */
  getUserInfo: (context) => {
    try {
      console.log('👤 === ПОЛУЧЕНИЕ ИНФОРМАЦИИ О ПОЛЬЗОВАТЕЛЕ ===');
      
      // Получаем контекст из Kaiten SDK
      if (context && typeof context.getContext === 'function') {
        const sdkContext = context.getContext();
        console.log('📋 SDK контекст:', sdkContext);
        
        if (sdkContext.user_id) {
          const userInfo = {
            user_id: sdkContext.user_id,
            id: sdkContext.user_id, // Дублируем для совместимости
            name: `User ${sdkContext.user_id}`, // Имя не предоставляется в контексте
            email: null, // Email не предоставляется в контексте
            login: null, // Login не предоставляется в контексте
            domain: HRAddonUtils.extractDomainFromUrl() // Извлекаем домен из URL
          };
          
          console.log('✅ Данные пользователя из SDK:', userInfo);
          return userInfo;
        }
      }
      
      // Fallback для разработки
      console.log('⚠️ SDK недоступен, используем fallback');
      return {
        user_id: 'dev_user_456',
        id: 456,
        name: 'Development User',
        email: 'dev@example.com',
        login: 'dev_user',
        domain: HRAddonUtils.extractDomainFromUrl()
      };
    } catch (error) {
      console.error('❌ Ошибка получения информации о пользователе:', error);
      return {
        user_id: 'error_user',
        id: 999,
        name: 'Error User',
        email: 'error@example.com',
        login: 'error_user',
        domain: HRAddonUtils.extractDomainFromUrl()
      };
    }
  },

  /**
   * Извлечение Kaiten домена (НЕ домена аддона!)
   */
  extractDomainFromUrl: () => {
    try {
      // Сначала проверяем referrer (если iframe открыт из Kaiten)
      if (document.referrer) {
        const referrerUrl = new URL(document.referrer);
        if (referrerUrl.hostname.includes('kaiten.ru')) {
          console.log('Kaiten домен из referrer:', referrerUrl.hostname);
          return referrerUrl.hostname;
        }
      }
      
      // Проверяем параметр URL kaiten_domain  
      const urlParams = new URLSearchParams(window.location.search);
      const kaitenDomainParam = urlParams.get('kaiten_domain');
      if (kaitenDomainParam && kaitenDomainParam.includes('kaiten.ru')) {
        console.log('Kaiten домен из URL параметра:', kaitenDomainParam);
        return kaitenDomainParam;
      }
      
      // Если текущий hostname содержит kaiten.ru (маловероятно для аддона)
      const hostname = window.location.hostname;
      if (hostname.includes('kaiten.ru')) {
        return hostname;
      }
      
      // Fallback для разработки и продакшена
      console.log('Используется fallback Kaiten домен: company.kaiten.ru');
      return 'company.kaiten.ru';
    } catch (error) {
      console.error('❌ Ошибка извлечения Kaiten домена:', error);
      return 'company.kaiten.ru';
    }
  },

  /**
   * 🎯 ЦЕНТРАЛИЗОВАННАЯ ФУНКЦИЯ ПОЛУЧЕНИЯ ID КАРТОЧКИ KAITEN
   * Определяет реальный ID карточки из различных источников
   */
  getCurrentCardId: () => {
    console.log('🔍 === ПОЛУЧЕНИЕ ID КАРТОЧКИ KAITEN ===');
    
    let cardId = null;
    let source = 'неизвестно';
    
    // 1. Приоритет: Данные из Kaiten SDK (глобальная переменная)
    if (window.cardInfo && window.cardInfo.id) {
      cardId = window.cardInfo.id;
      source = 'Kaiten SDK (window.cardInfo)';
      console.log(`✅ ID карточки из ${source}: ${cardId}`);
      return cardId;
    }
    
    // 2. Резерв: Прямое обращение к iframe.getContext()
    try {
      if (typeof iframe !== 'undefined' && typeof iframe.getContext === 'function') {
        const context = iframe.getContext();
        if (context && context.card_id) {
          cardId = context.card_id;
          source = 'Kaiten SDK iframe.getContext()';
          console.log(`✅ ID карточки из ${source}: ${cardId}`);
          
          // Сохраняем дополнительные данные SDK в глобальные переменные
          if (context.board_id) {
            window.kaitenBoardId = context.board_id;
            console.log('📝 Board ID сохранен:', context.board_id);
          }
          if (context.user_id) {
            window.kaitenUserId = context.user_id;
            console.log('📝 User ID сохранен:', context.user_id);
          }
          if (context.company_id) {
            window.kaitenCompanyId = context.company_id;
            console.log('📝 Company ID сохранен:', context.company_id);
          }
          
          return cardId;
        }
      }
    } catch (e) {
      console.warn('Ошибка при получении context из iframe:', e);
    }
    
    // 3. Резерв: URL параметры (kaiten_card_id)
    try {
      const urlParams = new URLSearchParams(window.location.search);
      if (urlParams.get('kaiten_card_id')) {
        cardId = parseInt(urlParams.get('kaiten_card_id'));
        source = 'URL параметр kaiten_card_id';
      }
    } catch (e) {
      console.warn('Ошибка при извлечении kaiten_card_id из URL:', e);
    }
    
    // 4. Резерв: URL параметры (card_id) 
    if (!cardId) {
      try {
        const urlParams = new URLSearchParams(window.location.search);
        if (urlParams.get('card_id')) {
          cardId = parseInt(urlParams.get('card_id'));
          source = 'URL параметр card_id';
        }
      } catch (e) {
        console.warn('Ошибка при извлечении card_id из URL:', e);
      }
    }
    
    // 5. Резерв: Hash параметры
    if (!cardId) {
      try {
        const hashParams = new URLSearchParams(window.location.hash.substring(1));
        if (hashParams.get('kaiten_card_id')) {
          cardId = parseInt(hashParams.get('kaiten_card_id'));
          source = 'Hash параметр kaiten_card_id';
        } else if (hashParams.get('card_id')) {
          cardId = parseInt(hashParams.get('card_id'));
          source = 'Hash параметр card_id';
        }
      } catch (e) {
        console.warn('Ошибка при извлечении ID из hash:', e);
      }
    }
    
    // 6. Последний резерв: Bundle данные
    if (!cardId && window.bundleCardId) {
      cardId = window.bundleCardId;
      source = 'Bundle данные (window.bundleCardId)';
    }
    
    // 7. Fallback для разработки
    if (!cardId) {
      cardId = 123;
      source = 'Fallback для разработки';
      console.warn('⚠️ Используем fallback ID карточки:', cardId);
    }
    
    console.log(`🎯 ИТОГ: ID карточки = ${cardId} (источник: ${source})`);
    console.log(`📍 URL: ${window.location.href}`);
    console.log(`📍 Search params: ${window.location.search}`);
    console.log(`📍 Hash params: ${window.location.hash}`);
    console.log(`📍 window.cardInfo:`, window.cardInfo);
    console.log(`📍 window.bundleCardId:`, window.bundleCardId);
    
    return cardId;
  },

  /**
   * Получить токен из хранилища
   * @param {Object} context - Контекст Kaiten SDK
   * @returns {Promise<string|null>} - Токен или null
   */
  getToken: async (context) => {
    try {
      const tokenData = await context.getData('user', 'private', 'hrTokenData');
      return tokenData?.encrypted_token || null;
    } catch (error) {
      console.error('❌ Ошибка получения токена:', error);
      return null;
    }
  },

  /**
   * Централизованная функция для API запросов с автоматическим добавлением токена
   * @param {string} endpoint - API endpoint (относительный путь без /api/)
   * @param {Object} options - Опции fetch (method, body, headers и т.д.)
   * @param {Object} context - Контекст Kaiten SDK для получения токена
   * @returns {Promise<Response>} - Promise с ответом fetch
   */
  apiFetch: async (endpoint, options = {}, context = null) => {
    const apiUrl = HRAddonUtils.getApiUrl();
    const url = endpoint.startsWith('http') ? endpoint : `${apiUrl}${endpoint.startsWith('/') ? endpoint : '/' + endpoint}`;
    
    // Получаем токен если передан контекст
    let token = null;
    if (context) {
      token = await HRAddonUtils.getToken(context);
    }
    
    // Формируем headers
    const headers = {
      ...(options.headers || {})
    };
    
    // Добавляем Content-Type только если это НЕ FormData
    // (для FormData браузер сам установит правильный Content-Type с boundary)
    if (!(options.body instanceof FormData)) {
      headers['Content-Type'] = 'application/json';
    }
    
    // Добавляем токен в заголовок X-Kaiten-Token
    if (token) {
      headers['X-Kaiten-Token'] = token;
    }
    
    // Объединяем опции
    const fetchOptions = {
      ...options,
      headers
    };
    
    console.log(`🌐 API Request: ${options.method || 'GET'} ${url}`);
    if (token) {
      console.log(`🔐 Token: ${token.substring(0, 10)}...`);
    }
    
    try {
      const response = await fetch(url, fetchOptions);
      
      // Если 403 - токен невалидный, отозван или пользователь не авторизован
      if (response.status === 403) {
        console.warn('🚫 Получен 403 Forbidden - токен невалидный или отозван');
        
        // Удаляем невалидный токен
        if (context) {
          await HRAddonUtils.removeTokenFromStorage(context);
        }
        
        // Бросаем ошибку с информацией о необходимости повторной авторизации
        throw new Error('TOKEN_EXPIRED');
      }
      
      return response;
    } catch (error) {
      if (error.message === 'TOKEN_EXPIRED') {
        throw error;
      }
      console.error(`❌ Ошибка API запроса к ${url}:`, error);
      throw error;
    }
  },

  /**
   * Показать форму ввода токена (универсальная для всех страниц)
   * @param {Object} iframe - Экземпляр Kaiten SDK iframe
   * @param {Object} userInfo - Информация о пользователе
   * @param {Function} onSuccess - Callback при успешном сохранении токена
   * @param {Function} onCancel - Callback при отмене (опционально)
   */
  showTokenSetupForm: (iframe, userInfo, onSuccess, onCancel = null) => {
    const container = document.body;
    
    // Создаем модальное окно
    const modal = document.createElement('div');
    modal.id = 'tokenSetupModal';
    modal.style.cssText = `
      position: fixed;
      top: 0;
      left: 0;
      width: 100%;
      height: 100%;
      background: rgba(0,0,0,0.6);
      backdrop-filter: blur(4px);
      display: flex;
      align-items: center;
      justify-content: center;
      z-index: 9999;
    `;
    
    modal.innerHTML = `
      <div style="background: white; padding: 24px; border-radius: 8px; max-width: 500px; width: 90%; box-shadow: 0 4px 12px rgba(0,0,0,0.15);">
        <h3 style="margin: 0 0 16px 0; font-size: 18px; color: #007acc;">
          🔐 Настройка доступа к Kaiten API
        </h3>
        
        <div style="margin-bottom: 16px; padding: 12px; background: #f0f8ff; border-left: 4px solid #007acc; font-size: 14px;">
          <strong>Для работы нужен ваш API токен:</strong><br>
          1. Перейдите в <a href="https://${userInfo.domain}/profile/api-key" target="_blank" style="color: #007acc;">Профиль → API-ключи</a><br>
          2. Создайте новый ключ или скопируйте существующий<br>
          3. Вставьте токен в поле ниже
        </div>
        
        <div style="margin-bottom: 16px;">
          <label style="display: block; margin-bottom: 4px; font-weight: 500; font-size: 14px;">API Токен:</label>
          <input 
            type="password" 
            id="tokenInput" 
            placeholder="Введите ваш API токен..."
            maxlength="200"
            style="width: 100%; padding: 8px 12px; border: 1px solid #ddd; border-radius: 4px; font-size: 14px; box-sizing: border-box;"
          >
          <div style="margin-top: 4px; font-size: 12px; color: #666;">
            Токен будет сохранен локально и зашифрован для безопасности
          </div>
        </div>
        
        <div style="display: flex; gap: 8px; justify-content: flex-end;">
          <button id="cancelTokenBtn" style="padding: 8px 16px; border: 1px solid #ddd; background: white; border-radius: 4px; cursor: pointer; font-size: 14px;">
            ❌ Отмена
          </button>
          <button id="saveTokenBtn" style="padding: 8px 16px; border: none; background: #007acc; color: white; border-radius: 4px; cursor: pointer; font-size: 14px; font-weight: 500;">
            💾 Сохранить токен
          </button>
        </div>
      </div>
    `;
    
    container.appendChild(modal);
    
    // Фокус на поле ввода
    setTimeout(() => document.getElementById('tokenInput').focus(), 100);
    
    // Обработчик отмены
    document.getElementById('cancelTokenBtn').addEventListener('click', () => {
      modal.remove();
      if (onCancel) {
        onCancel();
      } else {
        iframe.closePopup();
      }
    });
    
    // Обработчик сохранения
    document.getElementById('saveTokenBtn').addEventListener('click', async () => {
      const tokenInput = document.getElementById('tokenInput');
      const saveButton = document.getElementById('saveTokenBtn');
      const token = tokenInput.value.trim();
      
      if (!token) {
        alert('Пожалуйста, введите токен');
        tokenInput.focus();
        return;
      }
      
      try {
        saveButton.innerHTML = '<span style="display:inline-block;width:12px;height:12px;border:2px solid white;border-top-color:transparent;border-radius:50%;animation:spin 0.6s linear infinite;"></span> Проверяем...';
        saveButton.disabled = true;
        
        const apiUrl = HRAddonUtils.getApiUrl();
        
        // Валидируем токен
        const validationResponse = await fetch(`${apiUrl}/auth/token/validate`, {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({ token, domain: userInfo.domain })
        });
        
        if (!validationResponse.ok) {
          const errorData = await validationResponse.json();
          throw new Error(errorData.detail || 'Токен некорректен');
        }
        
        const validationResult = await validationResponse.json();
        console.log('✅ Токен валиден:', validationResult);
        
        // Сохраняем токен через API чтобы получить зашифрованную версию
        const saveResponse = await fetch(`${apiUrl}/auth/token/save`, {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({
            user_id: userInfo.user_id,
            token: token,
            domain: userInfo.domain
          })
        });
        
        if (!saveResponse.ok) {
          const errorData = await saveResponse.json();
          throw new Error(errorData.detail || 'Ошибка сохранения токена');
        }
        
        const saveResult = await saveResponse.json();
        console.log('✅ Токен сохранен на сервере:', saveResult);
        
        // Сохраняем зашифрованную версию в userData через SDK
        await iframe.setData('user', 'private', 'hrTokenData', saveResult.storage_data);
        
        console.log('✅ Токен передан в setData()');
        
        // КРИТИЧНО: Проверяем что данные РЕАЛЬНО сохранились
        let retries = 0;
        let savedData = null;
        while (retries < 10) {
          await new Promise(resolve => setTimeout(resolve, 200));
          savedData = await iframe.getData('user', 'private', 'hrTokenData');
          if (savedData && savedData.encrypted_token) {
            console.log(`✅ Токен подтверждён в userData после ${retries + 1} попыток`);
            break;
          }
          retries++;
          console.log(`⏳ Попытка ${retries}/10: данные ещё не синхронизированы...`);
        }
        
        if (!savedData || !savedData.encrypted_token) {
          throw new Error('Не удалось сохранить токен в userData после 10 попыток');
        }
        
        // Закрываем модалку
        modal.remove();
        
        // Вызываем callback успеха
        if (onSuccess) {
          await onSuccess();
        }
        
      } catch (error) {
        console.error('❌ Ошибка сохранения токена:', error);
        alert(`Ошибка: ${error.message}`);
        saveButton.innerHTML = '💾 Сохранить токен';
        saveButton.disabled = false;
        tokenInput.focus();
      }
    });
  }

};

// Добавляем CSS анимацию для спиннера
const style = document.createElement('style');
style.textContent = `
  @keyframes spin {
    to { transform: rotate(360deg); }
  }
`;
document.head.appendChild(style);

console.log('🔧 HR Addon Utils загружены [VERSION: 2.2.0] - добавлена универсальная форма ввода токена');

