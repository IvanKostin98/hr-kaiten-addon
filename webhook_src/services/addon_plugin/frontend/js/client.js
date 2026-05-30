/**
 * Главный модуль Kaiten HR Addon
 * Инициализация аддона и управление кнопками карточек
 */

// Проверяем доступность Kaiten SDK
if (typeof Addon !== 'undefined') {
  console.log('🚀 Kaiten HR Addon загружается... [TIMESTAMP: ' + new Date().toISOString() + ']');
  
  // Инициализируем аддон согласно Kaiten SDK
  Addon.initialize({
    
    /**
     * Настройки аддона (доступны администраторам пространства)
     */
    settings: (settingsContext) => {
      return settingsContext.openPopup({
        type: 'iframe',
        title: 'Настройки HR анкетирования',
        url: './hr-settings.html',
        height: 400,
        width: 600
      });
    },

    /**
     * Бейджи статуса на карточках
     * Показывают состояние заполнения анкеты
     */
    'card_facade_badges': async (badgeContext) => {
      try {
        // TODO: Получить статус заполнения анкеты для карточки
        // const cardId = badgeContext.getCardId();
        // const questionnaire_status = await getQuestionnaireStatus(cardId);
        
        // Заглушка для разработки
        const isCompleted = Math.random() > 0.5; // Случайное состояние для теста
        
        if (isCompleted) {
          return {
            text: '✅ Анкета заполнена',
            color: 'green'
          };
        } else {
          return {
            text: '📝 Анкета не заполнена', 
            color: 'red'
          };
        }
      } catch (error) {
        console.error('❌ Ошибка получения статуса анкеты:', error);
        return {
          text: '❓ Статус неизвестен',
          color: 'gray'
        };
      }
    },

    /**
     * Секция в теле карточки
     * Показывает краткую информацию или форму анкеты
     */
    'card_body_section': async (bodySectionContext) => {
      try {
        // TODO: Проверить есть ли данные анкеты для отображения
        // const cardId = bodySectionContext.getCardId();
        // const hasQuestionnaireData = await checkQuestionnaireData(cardId);
        
        // Заглушка - показываем секцию только если есть данные
        const hasData = Math.random() > 0.7; // 30% вероятность показать секцию
        
        if (hasData) {
          return [{
            title: '📋 HR Анкета',
            content: {
              type: 'iframe',
              url: bodySectionContext.signUrl('./hr-summary.html', { 
                randomNumber: Math.random() 
              }),
              height: 200,
            }
          }];
        }
        
        return []; // Не показываем секцию если нет данных
      } catch (error) {
        console.error('❌ Ошибка загрузки секции анкеты:', error);
        return [];
      }
    },

    /**
     * Кнопки действий на карточках
     * Основная функциональность аддона
     */
    'card_buttons': async (cardButtonsContext) => {
      const buttons = [];
      
      try {
        console.log('🔘 Инициализация кнопок HR аддона...');
        
        // Основная кнопка создания/редактирования HR анкеты
        buttons.push({
          text: '📋 HR Анкета',
          callback: (buttonContext) => {
            console.log('📝 Открытие HR анкеты...');
            return buttonContext.openPopup({
              type: 'iframe',
              title: 'HR Анкетирование',
              url: './hr-questionnaire.html',
              height: 600,
              width: 800,
            });
          }
        });

        // Проверяем наличие сохраненного токена пользователя
        let hasValidToken = false;
        try {
          // Проверяем LocalStorage через Kaiten SDK userData
          const tokenData = await cardButtonsContext.getData('user', 'private', 'hrTokenData');
          if (tokenData && tokenData.encrypted_token) {
            console.log('🔑 Найден сохраненный токен пользователя');
            hasValidToken = true;
          }
        } catch (error) {
          console.log('🔍 Токен пользователя не найден');
          hasValidToken = false;
        }

        // Условно показываем кнопку выхода только если есть токен
        if (hasValidToken) {
          buttons.push({
            text: '🚪 Выйти из HR системы',
            callback: (buttonContext) => {
              console.log('🚪 Выход из HR системы...');
              return buttonContext.openPopup({
                type: 'iframe',
                title: 'Выход из HR системы',
                url: './hr-logout.html',
                height: 300,
                width: 500,
              });
            }
          });
        }

        console.log(`✅ Загружено кнопок: ${buttons.length}`);
        return buttons;

      } catch (error) {
        console.error('❌ Ошибка инициализации кнопок:', error);
        
        // Возвращаем минимальную кнопку в случае ошибки
        return [{
          text: '📋 HR Анкета',
          callback: (buttonContext) => {
            return buttonContext.openPopup({
              type: 'iframe',
              title: 'HR Анкетирование',
              url: './hr-questionnaire.html',
              height: 600,
              width: 800,
            });
          }
        }];
      }
    }

  });

  console.log('✅ Kaiten HR Addon успешно инициализирован [VERSION: 1.0.3]');

} else {
  const timestamp = new Date().toISOString();
  console.log(`⚠️ Kaiten SDK недоступен - аддон работает в режиме разработки [VERSION: 1.0.3] [TIMESTAMP: ${timestamp}]`);
  console.log('ℹ️ Для тестирования загрузите аддон в интерфейсе Kaiten');
}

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
  },

  /**
   * Проверка статуса токена из LocalStorage
   */
  checkTokenStatus: async (context) => {
    try {
      const tokenData = await context.getData('user', 'private', 'hrTokenData');
      return {
        hasToken: !!(tokenData && tokenData.encrypted_token),
        tokenData: tokenData
      };
    } catch (error) {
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
    try {
      await context.setData('user', 'private', 'hrTokenData', tokenData);
      console.log('✅ Токен сохранен в LocalStorage');
      return true;
    } catch (error) {
      console.error('❌ Ошибка сохранения токена:', error);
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
      // TODO: Получить реальную информацию о пользователе из Kaiten SDK
      return {
        user_id: 'user_' + Math.random().toString(36).substr(2, 9), // Заглушка
        domain: 'company.kaiten.ru' // Заглушка, должно извлекаться из URL
      };
    } catch (error) {
      console.error('❌ Ошибка получения информации о пользователе:', error);
      return {
        user_id: 'unknown_user',
        domain: 'company.kaiten.ru'
      };
    }
  }

};