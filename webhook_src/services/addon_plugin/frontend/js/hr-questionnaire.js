// ============================================================
// HR QUESTIONNAIRE - MAIN MODULE
// ============================================================
// Handles authentication, data loading, navigation, and saving
// Dependencies: hr-utils.js, client.js, localStorage-manager.js
// ============================================================

// ============================================================
// SECTION 1: GLOBAL VARIABLES & INITIALIZATION
// ============================================================

// Глобальные переменные для iframe, данных пользователя и карточки
        window.iframe = Addon.iframe();
        let cardInfo = null;
        let userInfo = null;
        
        /**
         * Универсальная функция для получения API URL с fallback
         */
        function getApiUrl() {
            if (typeof HRAddonUtils !== 'undefined' && HRAddonUtils.getApiUrl) {
                return HRAddonUtils.getApiUrl();
            }
            // Fallback - динамически определяем API URL
            const protocol = window.location.protocol;
            const hostname = window.location.hostname;
            const port = window.location.port;
            
            if (hostname === 'localhost' || hostname === '127.0.0.1') {
                return `${protocol}//${hostname}:1111/api`;
            } else {
                return `${protocol}//${hostname}/api`;
            }
        }
        
        window.iframe.render(async () => {
            console.log('🚀 Инициализация HR анкетирования...');
            
            // Ожидаем загрузки HRAddonUtils
            let attempts = 0;
            while (typeof HRAddonUtils === 'undefined' && attempts < 50) {
                console.log(`⏳ Ожидание загрузки HRAddonUtils... (попытка ${attempts + 1})`);
                await new Promise(resolve => setTimeout(resolve, 100));
                attempts++;
            }
            
            if (typeof HRAddonUtils === 'undefined') {
                throw new Error('HRAddonUtils не загружен после 5 секунд ожидания');
            }
            
            console.log('✅ HRAddonUtils успешно загружен');
            
            try {
                // Получаем информацию о пользователе из контекста
                const userInfo = HRAddonUtils.getUserInfo(window.iframe);
                console.log('👤 Информация о пользователе:', userInfo);
                
                // Проверяем статус токена
                console.log('🔍 === НАЧИНАЕМ ПРОВЕРКУ ТОКЕНА ===');
                
                
                
                const tokenStatus = await HRAddonUtils.checkTokenStatus(window.iframe);
                console.log('🔑 Статус токена:', tokenStatus);
                
                if (!tokenStatus.hasToken) {
                    // Токена нет - показываем форму настройки
                    console.log('🔐 Токен отсутствует, показываем форму настройки');
                    
                    // Используем универсальную форму из hr-utils.js
                    HRAddonUtils.showTokenSetupForm(
                        iframe, 
                        userInfo, 
                        async () => {
                            // После успешного сохранения токена загружаем анкету
                            console.log('✅ Токен сохранен, загружаем анкету...');
                            const newTokenStatus = await HRAddonUtils.checkTokenStatus(iframe);
                            if (newTokenStatus.hasToken) {
                                await showQuestionnaireForm(newTokenStatus.tokenData);
                            }
                        }
                    );
                } else {
                    // Токен есть - проверяем его валидность
                    console.log('🔍 Проверяем сохраненный токен...');
                    
                    await checkAndShowQuestionnaire(tokenStatus.tokenData, userInfo);
                }
                
            } catch (error) {
                console.error('❌ Ошибка инициализации:', error);
                showErrorMessage('Ошибка загрузки анкеты: ' + error.message);
            }
        });

        // ============================================================
        // SECTION 2: TOKEN FORM (REMOVED - теперь используется HRAddonUtils.showTokenSetupForm)
        // ============================================================
        // Старый код showTokenSetupForm() и setupTokenFormHandlers() удален
        // Используем универсальную функцию из hr-utils.js для консистентности

        /**
         * Проверка токена и отображение анкеты
         */
        async function checkAndShowQuestionnaire(tokenData, userInfo) {
            try {
                console.log('🔍 Проверяем сохраненный токен...');
                
                // Проверяем токен из storage через API
                const checkResponse = await fetch(getApiUrl() + '/auth/token/check-storage', {
                    method: 'POST',
                    headers: {
                        'Content-Type': 'application/json',
                    },
                    body: JSON.stringify(tokenData)
                });
                
                if (!checkResponse.ok) {
                    console.log('❌ Токен невалидный, требуется повторная аутентификация');
                    
                    // Очищаем невалидный токен
                    await HRAddonUtils.removeTokenFromStorage(iframe);
                    
                    // Показываем форму настройки
                    HRAddonUtils.showTokenSetupForm(
                        iframe, 
                        userInfo, 
                        async () => {
                            console.log('✅ Токен пересохранен, перезагружаем анкету...');
                            const newTokenStatus = await HRAddonUtils.checkTokenStatus(iframe);
                            if (newTokenStatus.hasToken) {
                                await showQuestionnaireForm(newTokenStatus.tokenData);
                            }
                        }
                    );
                    return;
                }
                
                const checkResult = await checkResponse.json();
                console.log('✅ Проверка токена завершена:', checkResult);
                
                if (checkResult.needs_revalidation) {
                    console.log('🔄 Токен обновлен после ревалидации');
                    // Обновляем данные в LocalStorage
                    await HRAddonUtils.saveTokenToStorage(iframe, checkResult.updated_data.token_data);
                }
                
                // Показываем форму анкетирования
                await showQuestionnaireForm(tokenData);
                
            } catch (error) {
                console.error('❌ Ошибка проверки токена:', error);
                
                // При ошибке показываем форму настройки
                HRAddonUtils.showTokenSetupForm(
                    iframe, 
                    userInfo, 
                    async () => {
                        console.log('✅ Токен сохранен после ошибки, перезагружаем...');
                        const newTokenStatus = await HRAddonUtils.checkTokenStatus(iframe);
                        if (newTokenStatus.hasToken) {
                            await showQuestionnaireForm(newTokenStatus.tokenData);
                        }
                    }
                );
            }
        }

        /**
         * Отображение формы анкетирования
         */
        async function showQuestionnaireForm(tokenData) {
            const content = document.getElementById('hrQuestionnaireContent');
            
            // Получаем контекст карточки из iframe с fallback для разработки
            try {
                console.log('🔍 Получаем данные карточки из iframe...');
                
                // Проверяем что iframe существует и имеет необходимые методы
                if (!iframe) {
                    throw new Error('iframe не инициализирован');
                }
                
                if (typeof iframe.getContext !== 'function') {
                    throw new Error('iframe.getContext не является функцией');
                }
                
                // Получаем контекст из Kaiten SDK
                
                const context = iframe.getContext();
                console.log('🔍 Полный контекст Kaiten SDK:', context);
                
                // Извлекаем данные карточки из контекста (правильная структура)
                if (context.card_id) {
                    cardInfo = {
                        id: context.card_id,
                        boardId: context.board_id,
                        boardName: 'Board ' + context.board_id, // Название доски не в контексте
                        companyId: context.company_id
                    };
                    
                    // Сохраняем данные глобально
                    window.kaitenBoardId = context.board_id;
                    window.kaitenCompanyId = context.company_id;
                    window.cardInfo = cardInfo; // Сохраняем cardInfo глобально для getCurrentCardId
                    
                    console.log('✅ SDK данные получены успешно');
                } else {
                    throw new Error('Нет card_id в контексте SDK');
                }
                
                // Извлекаем данные пользователя из контекста (правильная структура)
                if (context.user_id) {
                    // Определяем Kaiten домен из referrer или используем fallback
                    let kaitenDomain = 'company.kaiten.ru'; // Fallback
                    
                    if (document.referrer) {
                        try {
                            const referrerUrl = new URL(document.referrer);
                            if (referrerUrl.hostname.includes('kaiten.ru')) {
                                kaitenDomain = referrerUrl.hostname;
                            }
                        } catch (e) {
                            console.log('Не удалось извлечь домен из referrer:', e);
                        }
                    }
                    
                    userInfo = {
                        id: context.user_id,
                        user_id: context.user_id, // Дублируем для совместимости
                        name: `User ${context.user_id}`, // Имя пользователя не в контексте
                        email: null, // Email не в контексте
                        login: null, // Login не в контексте
                        domain: kaitenDomain
                    };
                    
                    console.log('👤 Инициализирован userInfo:', {
                        user_id: userInfo.user_id,
                        domain: userInfo.domain,
                        referrer: document.referrer,
                        kaitenDomain: kaitenDomain
                    });
                } else {
                    throw new Error('Нет user_id в контексте SDK');
                }
                
                console.log('📄 CardInfo из SDK:', cardInfo);
                console.log('👤 UserInfo из SDK:', userInfo);
                
                // Проверяем что у нас есть реальные данные
                if (!cardInfo || !cardInfo.id) {
                    throw new Error('CardInfo пустой или нет ID карточки');
                }
                
                // SDK данные получены, board_id извлекается из getContext() в loadQuestionnaireData
                console.log('✅ SDK данные получены');
                
                console.log('✅ Глобальные переменные установлены:');
                console.log('  - cardInfo:', cardInfo);
                console.log('  - userInfo:', userInfo);
            } catch (error) {
                console.log('⚠️ Ошибка получения контекста iframe, используем fallback для разработки');
                console.log(`📋 Причина: ${error.message}`);
                console.log('🔧 Это нормально для среды разработки без Kaiten SDK');
                
                // 🎯 ИСПОЛЬЗУЕМ ЦЕНТРАЛИЗОВАННУЮ ФУНКЦИЮ ПОЛУЧЕНИЯ ID КАРТОЧКИ
                const cardId = HRAddonUtils.getCurrentCardId();
                
                // Fallback данные для разработки
                cardInfo = {
                    id: cardId,
                    boardName: 'HR_Questionnaire'
                };
                userInfo = {
                    id: 456,
                    name: 'Test User',
                    email: 'test@example.com'
                };
                
                console.log('🔄 Использованы fallback данные:');
                console.log('  - cardInfo:', cardInfo);
                console.log('  - userInfo:', userInfo);
            }
            
            // Проверяем что данные получены
            if (!cardInfo || !cardInfo.id || !userInfo || !userInfo.id) {
                console.log('❌ Недостаточно данных для формирования URL анкеты');
                
                content.innerHTML = `
                    <div style="text-align: center; padding: 20px;">
                        <h3 style="margin: 0 0 12px 0; font-size: 18px; color: #dc3545;">
                            ❌ Ошибка загрузки
                        </h3>
                        <p style="margin: 0 0 20px 0; font-size: 14px; color: #666;">
                            Не удалось получить данные карточки или доски для загрузки анкеты
                        </p>
                        <button onclick="iframe.closePopup()" class="btn btn-secondary">
                            Закрыть
                        </button>
                    </div>
                `;
                return;
            }
            
            // Вместо iframe - загружаем форму анкетирования прямо сюда
            console.log('🚀 Загружаем форму анкетирования для карточки:', cardInfo.id);
            
            
            
            content.innerHTML = `
                <div style="padding: 0;">
                    <div id="loadingForm" style="text-align: center; padding: 16px;">
                        <div class="loading"></div>
                        <p style="margin: 8px 0; font-size: 14px;">Загружаем анкету...</p>
                    </div>
                    <div id="questionnaireFormContainer" style="display: none;">
                        <!-- Форма будет загружена сюда -->
                    </div>
                </div>
            `;
            
            // Загружаем данные анкеты через ОПТИМИЗИРОВАННЫЙ FAST endpoint
            try {
                await loadQuestionnaireData(cardInfo, userInfo);
            } catch (error) {
                // Если токен истёк - показываем форму авторизации
                if (error.message === 'TOKEN_EXPIRED') {
                    console.warn('🔐 Токен истёк при загрузке анкеты, требуется повторная авторизация');
                    alert('Ваша сессия истекла. Пожалуйста, введите токен заново.');
                    HRAddonUtils.showTokenSetupForm(
                        iframe, 
                        userInfo, 
                        async () => {
                            console.log('✅ Токен обновлен после истечения, перезагружаем...');
                            const newTokenStatus = await HRAddonUtils.checkTokenStatus(iframe);
                            if (newTokenStatus.hasToken) {
                                await showQuestionnaireForm(newTokenStatus.tokenData);
                            }
                        }
                    );
                } else {
                    throw error;
                }
            }
        }
        
        /**
         * УДАЛЕНО: Старая функция loadQuestionnaireBundle заменена на complete-bundle endpoint
         * Теперь используется /bundle/complete endpoint который возвращает полную структуру с validation_rules и dependencies
         */
        
        /**
         * УДАЛЕНО: unpackOptimizedBundle() - больше не нужно, так как complete-bundle 
         * возвращает данные в правильном формате сразу
         */

        // ============================================================
        // SECTION 2: DATA LOADING & API CALLS
        // ============================================================

        /**
         * Загрузка данных анкеты через БЫСТРЫЙ endpoint (ОСНОВНОЙ МЕТОД)
         */
        async function loadQuestionnaireData(cardInfo, userInfo) {
            try {
                // Получаем board_id из Kaiten SDK
                let boardId = 1; // fallback значение
                debugger;

                console.log('🔍 ', iframe);
                // 1. Получаем board_id из Kaiten SDK getContext()
                try {
                    const context = iframe.getContext();
                    console.log('🔍 SDK Context:', context);
                    
                    if (context && context.board_id) {
                        boardId = context.board_id;
                        console.log('✅ Board ID получен из SDK:', boardId);
                    } else {
                        console.warn('⚠️ Board ID не найден в SDK контексте');
                    }
                } catch (e) {
                    console.error('❌ Ошибка получения board_id из SDK:', e);
                }
                
                console.log('📋 Итоговый board_id:', boardId);
                
                // Определяем card_id различными способами
                let cardId = null;
                
                // Проверяем доступность HRAddonUtils
                if (typeof HRAddonUtils !== 'undefined' && typeof HRAddonUtils.getCurrentCardId === 'function') {
                    console.log('🔧 HRAddonUtils доступен, вызываем getCurrentCardId...');
                    cardId = HRAddonUtils.getCurrentCardId();
                } else {
                    console.warn('⚠️ HRAddonUtils недоступен, используем fallback метод');
                    
                    // Fallback: определяем card_id самостоятельно
                    try {
                        const urlParams = new URLSearchParams(window.location.search);
                        if (urlParams.get('kaiten_card_id')) {
                            cardId = parseInt(urlParams.get('kaiten_card_id'));
                            console.log('✅ Card ID из URL параметров:', cardId);
                        } else if (urlParams.get('card_id')) {
                            cardId = parseInt(urlParams.get('card_id'));
                            console.log('✅ Card ID из URL параметров (card_id):', cardId);
                        } else {
                            cardId = 123; // Fallback для разработки
                            console.log('⚠️ Используем fallback Card ID:', cardId);
                        }
                    } catch (e) {
                        console.error('❌ Ошибка определения card_id:', e);
                        cardId = 123;
                    }
                }
                
                console.log('📋 Card ID для анкеты:', cardId);
                
                // НОВЫЙ ПОДХОД: Используем complete-bundle endpoint для получения полных данных
                console.log('🚀 Запрашиваем complete bundle для доски:', boardId);
                
                // Формируем URL для complete-bundle API (board-based)
                const bundleUrl = `${getApiUrl()}/questionnaires/bundle/complete`;
                const url = new URL(bundleUrl);
                url.searchParams.set('board_id', boardId);
                
                // Проверяем URL параметр force_new (если нажали "Начать сначала")
                const urlParams = new URLSearchParams(window.location.search);
                if (urlParams.get('force_new') === 'true') {
                    url.searchParams.set('force_new', 'true');
                    console.log('🔄 Форсируем загрузку актуального опросника (force_new=true)');
                }
                
                // Добавляем параметры для определения максимального просмотренного шага
                if (cardInfo && cardInfo.id) {
                    url.searchParams.set('kaiten_card_id', cardInfo.id);
                }
                if (userInfo && userInfo.id) {
                    url.searchParams.set('user_id', userInfo.id);
                }
                
                console.log('📦 Complete Bundle URL:', url.toString());
                
                const response = await HRAddonUtils.apiFetch(url.toString(), {}, window.iframe);
                if (!response.ok) {
                    // Проверяем, если это ошибка недоступности базы данных
                    if (response.status === 503) {
                        try {
                            const errorData = await response.json();
                            if (errorData.detail && errorData.detail.error_type === 'DATABASE_UNAVAILABLE') {
                                alert(errorData.detail.user_message || 'База данных не доступна, обратитесь к администратору!');
                                if (typeof iframe !== 'undefined') {
                                    iframe.closePopup();
                                } else {
                                    window.close();
                                }
                                return;
                            }
                        } catch (e) {
                            // Если не удалось распарсить JSON, показываем общую ошибку БД
                            alert('База данных не доступна, обратитесь к администратору!');
                            if (typeof iframe !== 'undefined') {
                                iframe.closePopup();
                            } else {
                                window.close();
                            }
                            return;
                        }
                    }
                    throw new Error(`HTTP ${response.status}: ${response.statusText}`);
                }
                
                const completeBundle = await response.json();
                console.log('✅ Complete Bundle получен:', completeBundle);
                
                console.log('🔍 DEBUG: Проверяем структуру completeBundle:');
                console.log('  - completeBundle.current_answers:', completeBundle.current_answers);
                console.log('  - completeBundle.preloaded_options:', completeBundle.preloaded_options);
                console.log('  - Ключи preloaded_options:', Object.keys(completeBundle.preloaded_options || {}));
                console.log('  - Тип current_answers:', typeof completeBundle.current_answers);
                console.log('  - Ключи current_answers:', Object.keys(completeBundle.current_answers || {}));
                
                // 🚀 ОПТИМИЗАЦИЯ: Теперь ответы приходят в complete-bundle, второй запрос не нужен!
                const currentAnswers = completeBundle.current_answers || {};
                console.log('📝 Текущие ответы из bundle:', Object.keys(currentAnswers).length, 'ответов');
                
                // Новый формат данных от complete-bundle
                const bundleCompatibleData = {
                    questionnaire: completeBundle.questionnaire || {},
                    steps: completeBundle.steps || [],
                    preloaded_options: completeBundle.preloaded_options || {},
                    dependencies: completeBundle.dependencies || {},
                    validation_rules: completeBundle.validation_rules || {},
                    current_answers: currentAnswers,  // ИСПРАВЛЕНО: используем current_answers вместо current_values
                    current_values: currentAnswers,   // Оставляем для обратной совместимости
                    // Информация о журнале и последнем шаге
                    last_answered_step: 1, // Определим динамически из ответов
                    journal_id: `journal_${cardInfo.id}_${userInfo.id}`,
                    completed_steps: [], // Определим динамически
                    board_id: boardId,
                    meta: completeBundle.meta || {}
                };

                // === Устанавливаем максимальный просмотренный шаг из бэкенда ===
                const maxViewedStepFromBackend = completeBundle.max_viewed_step || 1;
                console.log(`📊 Максимальный просмотренный шаг получен с бэкенда: ${maxViewedStepFromBackend}`);
                
                // Устанавливаем глобальную переменную (приоритет над localStorage)
                window.bundleMaxViewedStep = maxViewedStepFromBackend;
                
                // Устанавливаем в localStorage для совместимости, но НЕ читаем из него при загрузке
                localStorage.setItem('questionnaire_max_viewed_step', maxViewedStepFromBackend.toString());
                
                // === [DEBUG] Сохраняем структуру шагов с флагами пропуска ===
                window.bundleSkipData = (completeBundle.steps || []).map(step => ({
                    step_num: step.step_num,
                    skip_conditions: step.conditions && step.conditions.skip_conditions ? step.conditions.skip_conditions : []
                }));
                
                console.log('🚦 DEBUG-1: Получены skip_conditions для шагов:', window.bundleSkipData);
                
                
                // Выводим детально условия для целевых шагов
                const targetSteps = [10, 11, 19, 20, 28, 29, 30, 31, 32, 33];
                targetSteps.forEach(stepNum => {
                    const stepData = window.bundleSkipData.find(s => s.step_num === stepNum);
                    if (stepData && stepData.skip_conditions.length > 0) {
                        console.log(`🎯 [SKIP] Шаг ${stepNum} имеет условия пропуска:`, stepData.skip_conditions);
                    } else {
                        console.log(`⚪ [SKIP] Шаг ${stepNum} БЕЗ условий пропуска`);
                    }
                });
                
                // === Инициализируем отслеживание ответов для системы пропуска ===
                window.bundleCurrentAnswers = {};
                console.log('🎯 [SKIP] Инициализирована система отслеживания ответов для пропусков');
                
                

                // Устанавливаем глобальные переменные для Bundle режима
                window.bundleCardId = cardInfo.id;
                window.bundleBoardId = boardId;
                console.log(`📋 Bundle переменные: cardId=${window.bundleCardId}, boardId=${window.bundleBoardId}`);

                // Рендерим форму
                await renderBundleForm(bundleCompatibleData, cardInfo, userInfo);
                
            } catch (error) {
                console.error('❌ Ошибка загрузки анкеты:', error);
                
                const content = document.getElementById('hrQuestionnaireContent');
                content.innerHTML = `
                    <div style="text-align: center; padding: 20px;">
                        <h3 style="margin: 0 0 12px 0; font-size: 16px; color: #dc3545;">
                            ❌ Ошибка загрузки анкеты
                        </h3>
                        <p style="margin: 0 0 16px 0; font-size: 13px; color: #666;">
                            ${error.message}
                        </p>
                        <button onclick="location.reload()" class="btn btn-primary">
                            🔄 Попробовать снова
                        </button>
                        <button onclick="iframe.closePopup()" class="btn btn-secondary">
                            ❌ Закрыть
                        </button>
                    </div>
                `;
            }
        }
        
        /**
         * Рендер формы анкетирования на основе bundle (НОВЫЙ БЫСТРЫЙ МЕТОД)
         */
        async function renderBundleForm(bundleData, cardInfo, userInfo) {
            try {
                const renderStartTime = performance.now();
                console.log('🎨 BUNDLE: Рендерим форму на основе bundle данных');
                
                if (!bundleData) {
                    throw new Error('Bundle данные не предоставлены');
                }
                
                // Новый формат: данные уже в правильной структуре, распаковка не нужна
                const bundle = bundleData; // Используем данные как есть
                console.log('🎯 BUNDLE: Используем данные complete-bundle без распаковки');
                
                // Проверяем наличие необходимых данных
                if (!bundle.steps || !Array.isArray(bundle.steps) || bundle.steps.length === 0) {
                    throw new Error('Bundle не содержит шагов анкеты');
                }
                
                // Сохраняем новые структуры данных в глобальных переменных
                window.bundleValidationRules = bundle.validation_rules || {};
                window.bundleDependencies = bundle.dependencies || {};
                console.log('📋 BUNDLE: Сохранены правила валидации:', Object.keys(window.bundleValidationRules).length);
                console.log('🔗 BUNDLE: Сохранены зависимости:', Object.keys(window.bundleDependencies).length);
                
                const loading = document.getElementById('loadingForm');
                const container = document.getElementById('questionnaireFormContainer');
                
                loading.style.display = 'none';
                container.style.display = 'block';
                
                console.log('🔍 DEBUG bundleData в renderBundleForm:');
                console.log('  - bundleData:', bundleData);
                console.log('  - bundleData.current_answers:', bundleData.current_answers);
                console.log('  - bundleData.current_values:', bundleData.current_values);
                console.log('  - Тип bundleData.current_answers:', typeof bundleData.current_answers);
                
                // Получаем текущие ответы из bundle данных (уже загружены с сервера)
                const currentAnswers = bundleData.current_answers || {};
                console.log('📝 BUNDLE: Используем ответы из complete-bundle:', Object.keys(currentAnswers).length, 'ответов');
                
                // ОТЛАДКА: Детали загруженных ответов  
                console.log('📝 BUNDLE: ДЕТАЛИ ОТВЕТОВ ИЗ BUNDLE:');
                const firstFewAnswers = Object.entries(currentAnswers).slice(0, 5);
                for (const [key, answer] of firstFewAnswers) {
                    console.log(`  ${key}: value="${answer.value}", guid="${answer.guid}"`);
                }
                if (Object.keys(currentAnswers).length > 5) {
                    console.log(`  ... и еще ${Object.keys(currentAnswers).length - 5} ответов`);
                }
                
                // Устанавливаем bundle как текущие данные
                currentBundle = bundle;
                
                console.log('🎯 BUNDLE: Рендерим форму:', {
                    questionnaire: bundle.questionnaire.name,
                    questions: bundle.steps.reduce((total, step) => total + step.questions.length, 0),
                    references: Object.keys(bundle.preloaded_options).length,
                    current_values: Object.keys(bundle.current_values || {}).length
                });
                
                // Заполняем данные формы
                const metaElement = document.getElementById('questionnaire-meta');
                if (metaElement) {
                    metaElement.textContent = JSON.stringify({
                        questionnaire: bundle.questionnaire,
                        cardInfo: cardInfo,
                        userInfo: userInfo
                    });
                }
                
                // Сохраняем текущие значения глобально
                if (bundle.current_values) {
                    window.currentValues = bundle.current_values;
                }
                
                // Используем существующую логику с bundle данными
                // Определяем начальный шаг: если сервер вернул last_answered_step — используем его, иначе 1
                const initialStep = bundle.last_answered_step ? bundle.last_answered_step : 1;

                const questionnaire_data = {
                    questionnaire: bundle.questionnaire,
                    current_step: initialStep,
                    current_answers: currentAnswers,
                    journal_id: bundle.journal_id || `journal_${cardInfo.id}_${userInfo.id}`,
                    user_id: userInfo.id,
                    card_id: cardInfo.id,
                    bundle: bundle,  // Добавляем bundle для быстрого доступа
                    preloaded_options: bundle.preloaded_options,
                    dependencies: bundle.dependencies
                };

                window.currentQuestionnaireData = questionnaire_data;
                window.bundleMode = true;
                
                // Генерируем баннер о изменении опросника (если нужно)
                let changedBanner = '';
                if (bundle.meta && bundle.meta.questionnaire_changed) {
                    changedBanner = `
                        <div class="alert alert-warning" style="margin-bottom: 20px; padding: 15px; background-color: #fff3cd; border: 1px solid #ffc107; border-radius: 4px;">
                            <strong>⚠️ Опросник был изменен</strong>
                            <p style="margin: 8px 0 0 0; font-size: 13px;">
                                Текущий опросник для доски изменен. Для использования нового опросника нажмите "Начать сначала" (текущие ответы будут удалены).
                            </p>
                            <button type="button" id="useNewQuestionnaireBtn" style="margin-top: 10px; padding: 8px 16px; background-color: #ff9800; color: white; border: none; border-radius: 4px; cursor: pointer; font-size: 13px;">
                                📝 Использовать новый опросник
                            </button>
                            <p style="margin: 8px 0 0 0; font-size: 12px; color: #856404;">
                                <em>Если старый и новый опросники имеют минимальные изменения, то вы можете на свой страх и риск использовать новый опросник! Если порядок и состав вопросов не менялся, то проблем быть не должно.</em>
                            </p>
                        </div>
                    `;
                }
                
                // Рендерим HTML с bundle кнопками навигации
                container.innerHTML = `
                    <div class="questionnaire-container">
                        ${changedBanner}
                        <form id="questionnaireForm" class="questionnaire-form">
                            <div class="questions-container">
                                ${generateBundleQuestionnaireSteps(bundle, currentAnswers)}
                            </div>
                            
                            <div class="navigation-buttons">
                                <div class="step-indicator">
                                    Шаг <span id="currentStepNumber">${initialStep}</span> из ${bundle.steps.length}
                                </div>
                                
                                <select id="stepSelector" onchange="bundleGoToStep(this.value)" class="step-selector">
                                    ${generateBundleStepSelector(bundle)}
                                </select>
                                
                                <div class="action-buttons">
                                    <button type="button" onclick="clearAndRestart()" class="btn btn-warning">
                                        🔄 Начать сначала
                                    </button>
                                    <button type="button" onclick="bundlePreviousStep()" class="btn btn-secondary" id="prevBtn">
                                        ← Назад
                                    </button>
                                    <button type="button" onclick="bundleNextStep()" class="btn btn-primary" id="nextBtn">
                                        Вперед →
                                    </button>
                                    <button type="button" onclick="saveAndClose()" class="btn btn-success">
                                        💾 Сохранить
                                    </button>
                                </div>
                            </div>
                        </form>
                    </div>
                `;
                
                // Сохраняем bundle данные глобально для навигации
                window.bundleData = bundle;
                
                // 🎯 Настраиваем bundle навигацию (это установит правильный стартовый шаг)
                setupBundleNavigation(bundle);
                
                // Показываем стартовый шаг (уже установленный в setupBundleNavigation)
                showBundleStep(window.currentBundleStep);
                
                console.log(`🚀 BUNDLE: Автопереход к шагу ${window.currentBundleStep} (из ${bundle.max_viewed_step || 'не указано'})`);
                const renderEndTime = performance.now();
                console.log(`⏱️ BUNDLE: Общее время рендеринга: ${(renderEndTime - renderStartTime).toFixed(2)}ms`);
                
                // === Инициализируем отслеживание ответов для системы пропуска ===
                setupAnswerTracking();
                
                // === Обработчик для кнопки "Использовать новый опросник" ===
                const useNewQuestionnaireBtn = document.getElementById('useNewQuestionnaireBtn');
                if (useNewQuestionnaireBtn) {
                    useNewQuestionnaireBtn.addEventListener('click', handleUseNewQuestionnaire);
                }
                
                console.log('✅ BUNDLE: Форма отрендерена и готова к мгновенной навигации!');
                
            } catch (error) {
                console.error('❌ BUNDLE: Ошибка при рендеринге:', error);
                throw error; // Пробрасываем ошибку выше
            }
        }

        /**
         * Генерация отдельного вопроса
         */
        /**
         * Сохранить текущий шаг и перейти к следующему (ОПТИМИЗИРОВАННАЯ ВЕРСИЯ)
         */
        async function nextStep() {
            try {
                // Сохраняем ответы текущего шага в LocalStorage
                saveCurrentAnswersToLocalStorage();
                
                // ИСПРАВЛЕНИЕ: Также сохраняем на сервер
                try {
                    await saveCurrentStep();
                    console.log('✅ Ответы сохранены на сервере');
                } catch (error) {
                    console.error('⚠️ Ошибка сохранения на сервере:', error);
                    // Продолжаем навигацию даже если сохранение на сервер не удалось
                }
                
                const data = window.currentQuestionnaireData;
                if (data.current_step < data.questionnaire.steps.length) {
                    data.current_step++;
                    
                    // Обновляем шаг в LocalStorage
                    window.localStorageManager.setCurrentStep(data.current_step);
                    
                    // Моментальная навигация - только обновляем отображение
                    updateStepDisplay();
                    
                    console.log(`➡️ Переход к шагу ${data.current_step} (мгновенно)`);
                } else {
                    console.log('📝 Достигнут последний шаг');
                }
            } catch (error) {
                console.error('❌ Ошибка перехода к следующему шагу:', error);
                alert('Ошибка при переходе к следующему шагу');
            }
        }

        /**
         * Сохранить текущий шаг и перейти к предыдущему (ОПТИМИЗИРОВАННАЯ ВЕРСИЯ)
         */
        async function previousStep() {
            // ИСПРАВЛЕНИЕ: Если используется Bundle режим, делегируем в bundlePreviousStep()
            if (window.bundleData) {
                bundlePreviousStep();
                return;
            }
            
            try {
                // Сохраняем ответы текущего шага в LocalStorage
                saveCurrentAnswersToLocalStorage();
                
                // ИСПРАВЛЕНИЕ: Также сохраняем на сервер
                try {
                    await saveCurrentStep();
                    console.log('✅ Ответы сохранены на сервере');
                } catch (error) {
                    console.error('⚠️ Ошибка сохранения на сервере:', error);
                    // Продолжаем навигацию даже если сохранение на сервер не удалось
                }
                
                const data = window.currentQuestionnaireData;
                if (data.current_step > 1) {
                    data.current_step--;
                    
                    // Обновляем шаг в LocalStorage
                    window.localStorageManager.setCurrentStep(data.current_step);
                    
                    // Моментальная навигация - только обновляем отображение
                    updateStepDisplay();
                    
                    console.log(`⬅️ Переход к шагу ${data.current_step} (мгновенно)`);
                } else {
                    console.log('📝 Достигнут первый шаг');
                }
            } catch (error) {
                console.error('❌ Ошибка перехода к предыдущему шагу:', error);
                alert('Ошибка при переходе к предыдущему шагу');
            }
        }

        /**
         * Перейти к конкретному шагу (ОПТИМИЗИРОВАННАЯ ВЕРСИЯ)
         */
        async function goToStep(stepNumber) {
            if (!stepNumber) return;
            
            try {
                // Сохраняем ответы текущего шага в LocalStorage
                saveCurrentAnswersToLocalStorage();
                
                // ИСПРАВЛЕНИЕ: Также сохраняем на сервер
                try {
                    await saveCurrentStep();
                    console.log('✅ Ответы сохранены на сервере');
                } catch (error) {
                    console.error('⚠️ Ошибка сохранения на сервере:', error);
                    // Продолжаем навигацию даже если сохранение на сервер не удалось
                }
                
                const data = window.currentQuestionnaireData;
                const newStep = parseInt(stepNumber);
                
                if (newStep >= 1 && newStep <= data.questionnaire.steps.length) {
                    data.current_step = newStep;
                    
                    // Обновляем шаг в LocalStorage
                    window.localStorageManager.setCurrentStep(data.current_step);
                    
                    // Моментальная навигация - только обновляем отображение
                    updateStepDisplay();
                    
                    console.log(`🎯 Переход к шагу ${data.current_step} (мгновенно)`);
                }
            } catch (error) {
                console.error('❌ Ошибка перехода к шагу:', error);
                alert('Ошибка при переходе к выбранному шагу');
            }
        }

        // ============================================================
        // SECTION 5: DATA SAVING & VALIDATION
        // ============================================================

        /**
         * Определяет к какому шагу относится вопрос по его ID
         */
        function getStepByQuestionId(questionId) {
            // Поддерживаем Bundle режим и обычный режим
            let steps = null;
            
            if (window.bundleData?.steps) {
                // Bundle режим
                steps = window.bundleData.steps;
            } else if (window.currentQuestionnaireData?.questionnaire?.steps) {
                // Обычный режим  
                steps = window.currentQuestionnaireData.questionnaire.steps;
            }
            
            if (!steps) {
                return null;
            }
            
            // Возвращаем ПОРЯДКОВЫЙ номер шага (1-based index), а НЕ step_num!
            for (let stepIndex = 0; stepIndex < steps.length; stepIndex++) {
                const step = steps[stepIndex];
                const questionsArray = step.questions || step.content || [];
                for (const question of questionsArray) {
                    const qNumber = question.questionNumber || question.question_num;
                    if (qNumber == questionId) {
                        // Возвращаем порядковый номер (stepIndex + 1), а не step_num из БД!
                        return stepIndex + 1;
                    }
                }
            }
            return null;
        }

        /**
         * Сохранить текущий шаг
         */
        async function saveCurrentStep() {
            console.log('🔥 === НАЧИНАЕМ СОХРАНЕНИЕ ТЕКУЩЕГО ШАГА ===');
            
            const form = document.getElementById('questionnaireForm');
            if (!form) {
                console.error('❌ Форма не найдена');
                return { success: false, error: 'Форма не найдена' };
            }

            // Проверяем Bundle режим или обычный режим
            const isBundleMode = !!window.bundleData;
            const questionnaireData = isBundleMode ? window.bundleData : window.currentQuestionnaireData;
            
            if (!questionnaireData) {
                console.error('❌ Данные анкеты не загружены (ни Bundle, ни обычный режим)');
                return { success: false, error: 'Данные анкеты не загружены' };
            }
            
            console.log(`📋 Режим сохранения: ${isBundleMode ? 'Bundle' : 'Обычный'}`);
            

            const answers = {};
            
            console.log('📋 Начинаем обход элементов формы напрямую...');
            
            // ОТЛАДКА: Проверяем что уже есть в глобальных данных
            const existingAnswers = window.currentQuestionnaireData?.current_answers || {};
            console.log('🔍 СУЩЕСТВУЮЩИЕ ОТВЕТЫ в global data:');
            for (const [qId, answerData] of Object.entries(existingAnswers)) {
                console.log(`  ${qId}: value="${answerData.value}", guid="${answerData.guid}"`);
            }

            // Получаем ТЕКУЩИЙ шаг для сохранения (а не максимально просмотренный!)
            // Пользователь может быть на шаге 2, но maxViewed=1 если он не переключался вперед
            const currentStep = window.currentBundleStep || getMaxViewedStep();
            console.log(`📏 === СБОР ОТВЕТОВ ДЛЯ СОХРАНЕНИЯ ===`);
            console.log(`  window.currentBundleStep: ${window.currentBundleStep}`);
            console.log(`  window.bundleMaxViewedStep: ${window.bundleMaxViewedStep}`);
            console.log(`  getMaxViewedStep(): ${getMaxViewedStep()}`);
            console.log(`  ИТОГО используем currentStep: ${currentStep}`);
            
            // Собираем ответы только до текущего шага (включительно)
            const formElements = form.querySelectorAll('[name^="question_"]');
            
            console.log(`🔍 Найдено элементов формы: ${formElements.length}`);
            // Логи элементов формы убраны для чистоты вывода
            
            for (const element of formElements) {
                const key = element.name;
                const questionId = key.replace('question_', '');
                
                // ДЛЯ МУЛЬТИСЕЛЕКТА: убираем суффикс _value для корректного поиска шага
                const questionIdForStepLookup = questionId.replace('_value', '');
                
                // DEBUG для multiselect
                if (questionId.includes('_value')) {
                    console.log(`🔍 MULTISELECT DEBUG: name="${element.name}", questionId="${questionId}", lookup="${questionIdForStepLookup}", value="${element.value}"`);
                }
                
                // Определяем к какому шагу относится этот вопрос
                const questionStep = getStepByQuestionId(questionIdForStepLookup);
                console.log(`🔍 Вопрос ${questionId}: questionStep=${questionStep}, currentStep=${currentStep}, пройдет проверку: ${questionStep && questionStep <= currentStep}`);
                
                // Сохраняем только если вопрос относится к текущему или предыдущим шагам
                if (questionStep && questionStep <= currentStep) {
                    // Вопрос найден и его шаг <= текущего шага
                    console.log(`✅ Вопрос ${questionId} проходит проверку (шаг ${questionStep} <= ${currentStep})`);
                } else {
                    console.log(`⏭️ Пропускаем вопрос ${questionId}: шаг ${questionStep || '?'} > текущий ${currentStep}`);
                    continue;
                }

                if (element && element.tagName === 'SELECT') {
                    // Для select полей получаем выбранную опцию
                    const selectedIndex = element.selectedIndex;
                    
                    if (selectedIndex > 0) { // проверяем что выбрана не пустая опция
                        const selectedOption = element.options[selectedIndex];
                        
                        let optionGuid = selectedOption.getAttribute('data-guid') || 
                                        selectedOption.dataset.guid || 
                                        null;
                        
                        answers[questionId] = {
                            value: selectedOption.text,
                            guid: optionGuid
                        };
                        
                        console.log(`✅ SELECT ${questionId}: "${answers[questionId].value}" (guid: ${optionGuid})`);
                    } else {
                        // ОТЛАДКА: Что происходит с незаполненными полями?
                        console.log(`⚠️ SELECT вопрос ${questionId} НЕ ЗАПОЛНЕН (selectedIndex = ${selectedIndex})`);
                        if (selectedIndex === 0) {
                            const emptyOption = element.options[0];
                            console.log(`  - Пустая опция: "${emptyOption.text}"`);
                            console.log(`  - Пустая опция value: "${emptyOption.value}"`);
                            console.log(`  - Пустая опция data-guid: "${emptyOption.getAttribute('data-guid')}"`);
                        }
                        // НЕ СОХРАНЯЕМ незаполненные поля!
                    }
                } else if (element && element.type === 'checkbox') {
                    // Проверяем если это multiselect checkbox
                    if (element.classList.contains('multiselect-checkbox')) {
                        // Это часть multiselect - пропускаем, обработаем через скрытое поле
                        console.log(`⏭️ Пропускаем multiselect checkbox ${questionId}`);
                        continue;
                    }
                    
                    // Boolean поля - сохраняем всегда как true/false
                    answers[questionId] = {
                        value: element.checked ? 'true' : 'false',
                        guid: null
                    };
                    console.log(`☑️ BOOLEAN поле ${questionId}: ${element.checked ? 'checked' : 'unchecked'}, сохраняем как ${element.checked ? 'true' : 'false'}`);
                } else if (element && element.name.endsWith('_value')) {
                    // Скрытое поле multiselect (содержит итоговое значение через запятую)
                    const actualQuestionId = element.name.replace('question_', '').replace('_value', '');
                    const multiselectValue = element.value.trim();
                    
                    console.log(`🔍 MULTISELECT PROCESSING: actualQuestionId="${actualQuestionId}", value="${multiselectValue}", isEmpty=${multiselectValue === ''}`);
                    
                    if (multiselectValue !== '') {
                        answers[actualQuestionId] = {
                            value: multiselectValue,
                            guid: null
                        };
                        console.log(`☑️☑️ MULTISELECT SAVED поле ${actualQuestionId}: value="${multiselectValue}"`);
                    } else {
                        console.log(`⚠️ MULTISELECT SKIPPED (пустое значение) для вопроса ${actualQuestionId}`);
                    }
                } else if (element && element.getAttribute('list')) {
                    // Input с datalist (новый тип для select с кастомным вводом)
                    const inputValue = element.value.trim();
                    
                    if (inputValue !== '') {
                        console.log(`🔍 INPUT с datalist для вопроса ${questionId}: value="${inputValue}"`);
                        
                        // Пытаемся найти GUID в соответствующей опции datalist
                        const datalistId = element.getAttribute('list');
                        const datalist = document.getElementById(datalistId);
                        let optionGuid = null;
                        
                        if (datalist) {
                            const options = datalist.querySelectorAll('option');
                            for (const option of options) {
                                // Сравниваем с учетом HTML-экранирования
                                if (option.value === inputValue || option.getAttribute('value') === inputValue) {
                                    optionGuid = option.getAttribute('data-guid');
                                    console.log(`  ✅ Найден GUID в datalist: "${optionGuid}"`);
                                    break;
                                }
                            }
                        }
                        
                        if (!optionGuid) {
                            console.log(`  ℹ️ GUID не найден - это кастомное значение`);
                        }
                        
                        answers[questionId] = {
                            value: inputValue,
                            guid: optionGuid || null
                        };
                        
                        console.log(`📝 DATALIST поле ${questionId}: value="${answers[questionId].value}", guid="${answers[questionId].guid}"`);
                    }
                } else if (element && element.value && element.value.trim() !== '') {
                    // Для остальных полей (input, textarea) берем значение напрямую
                    answers[questionId] = {
                        value: element.value.trim(),
                        guid: null
                    };
                    console.log(`📝 ТЕКСТОВОЕ поле ${questionId}: value="${answers[questionId].value}"`);
                }
            }

            console.log('💾 === СОБРАННЫЕ ОТВЕТЫ ===');
            for (const [qId, answerData] of Object.entries(answers)) {
                console.log(`  Вопрос ${qId}: value="${answerData.value}", guid="${answerData.guid}"`);
            }

            console.log('💾 Сохраняем ответы шага:', answers);

            // КРИТИЧЕСКАЯ ПРОВЕРКА: Ищем проблемные записи
            console.log('🚨 ПРОВЕРКА НА ПРОБЛЕМНЫЕ ЗАПИСИ:');
            for (const [qId, answerData] of Object.entries(answers)) {
                if (answerData.value === '' && answerData.guid && answerData.guid.length > 10) {
                    console.error(`🚨 НАЙДЕНА ПРОБЛЕМА в вопросе ${qId}:`);
                    console.error(`  - value пустое: "${answerData.value}"`);
                    console.error(`  - guid содержит текст: "${answerData.guid}"`);
                    console.error(`  ❌ Это неправильно! GUID не должен содержать текст должности!`);
                }
            }

            try {
                // Используем глобальные переменные, полученные при инициализации
                console.log('🔍 Проверяем глобальные переменные:');
                console.log('  - cardInfo:', cardInfo);
                console.log('  - userInfo:', userInfo);
                
                if (!userInfo || !cardInfo) {
                    console.error('❌ Глобальные данные пользователя или карточки не загружены');
                    return { success: false, error: 'Данные пользователя не загружены' };
                }
                
                let settings;
                try {
                    [settings] = await iframe.getSettings();
                } catch (error) {
                    console.warn('⚠️ Ошибка получения настроек iframe, используем fallback');
                    settings = { selectedQuestionnaireId: 7 };
                }
                
                // Определяем какой questionnaire_id передать при миграции
                let oldQuestionnaireId = null;
                if (window.useActualQuestionnaire && isBundleMode && window.bundleData?.meta) {
                    // При миграции передаем СТАРЫЙ questionnaire_id (loaded), чтобы бэкенд знал откуда маппить
                    oldQuestionnaireId = window.bundleData.meta.loaded_questionnaire_id;
                    console.log(`🔄 МИГРАЦИЯ: передаем старый questionnaire_id=${oldQuestionnaireId} для перемаппинга на ${window.bundleData.meta.actual_questionnaire_id}`);
                }
                
                const requestData = {
                    answers: answers,
                    current_step: isBundleMode ? window.currentBundleStep : window.currentQuestionnaireData.current_step,
                    kaiten_user_id: userInfo.id,  // ИСПРАВЛЕНИЕ: получаем из глобальной переменной
                    board_id: (isBundleMode ? window.bundleBoardId : window.currentQuestionnaireData.board_id) || 100001,
                    // Добавляем данные пользователя для автосоздания в базе
                    user_name: userInfo.name || userInfo.displayName || `User ${userInfo.id}`,
                    user_email: userInfo.email,
                    user_login: userInfo.login || userInfo.username
                };
                
                // Добавляем старый questionnaire_id для миграции (бэк будет использовать его для маппинга)
                if (oldQuestionnaireId) {
                    requestData.questionnaire_id = oldQuestionnaireId;
                    console.log(`  📤 Передаем старый questionnaire_id для миграции: ${oldQuestionnaireId}`);
                }
                
                // 🎯 ИСПОЛЬЗУЕМ ЦЕНТРАЛИЗОВАННУЮ ФУНКЦИЮ ПОЛУЧЕНИЯ ID КАРТОЧКИ
                const cardId = HRAddonUtils.getCurrentCardId();
                
                console.log('🚀 === ОТПРАВЛЯЕМ НА СЕРВЕР ===');
                console.log(`  Режим: ${isBundleMode ? 'Bundle' : 'Обычный'}`);
                console.log(`  URL: /api/forms/questionnaire/${cardId}/save`);
                console.log(`  current_step: ${requestData.current_step}`);
                console.log(`  kaiten_user_id: ${requestData.kaiten_user_id}`);
                console.log(`  board_id: ${requestData.board_id}`);
                console.log('  answers:');
                for (const [qId, answerData] of Object.entries(requestData.answers)) {
                    console.log(`    ${qId}: value="${answerData.value}", guid="${answerData.guid}"`);
                }
                
                
                
                const jsonString = JSON.stringify(requestData);
                console.log('📡 JSON строка для отправки:', jsonString);
                
                
                
                // Отправляем данные на сервер как JSON
                const response = await HRAddonUtils.apiFetch(`/forms/questionnaire/${cardId}/save`, {
                    method: 'POST',
                    headers: { 'Content-Type': 'application/json' },
                    body: jsonString
                }, window.iframe);

                if (!response.ok) {
                    const status = response.status;
                    let errData = {};
                    try {
                        const bodyText = await response.text();
                        if (bodyText && bodyText.trim()) {
                            errData = JSON.parse(bodyText);
                        }
                    } catch (parseErr) {
                        console.warn('Не удалось прочитать тело ответа при ошибке:', parseErr);
                    }
                    const isValidationError = status === 422 ||
                        (errData && (errData.errors && Object.keys(errData.errors).length > 0 || errData.detail === 'Ошибки валидации'));
                    if (isValidationError) {
                        const errors = errData.errors || {};
                        const messagesList = typeof errors === 'object' && !Array.isArray(errors)
                            ? Object.values(errors).filter(Boolean)
                            : [errors].filter(Boolean);
                        const messages = messagesList.join('\n');
                        const messageForUser = messages || errData.detail || 'Ошибки валидации. Проверьте заполнение полей.';
                        alert('Ошибки валидации:\n\n' + messageForUser);
                        return { success: false, validation_errors: true, error: messageForUser, errors: errors };
                    }
                    console.log(`❌ ОШИБКА ОТВЕТА СЕРВЕРА: ${status}`, errData);
                    const errMsg = errData.error || errData.detail || `Ошибка сохранения: ${status}`;
                    const e = new Error(errMsg);
                    e.responseData = errData;
                    e.status = status;
                    throw e;
                }

                const result = await response.json();
                console.log('🎉 === ОТВЕТ СЕРВЕРА ===');
                console.log(`  success: ${result.success}`);
                console.log(`  message: ${result.message}`);
                console.log(`  saved_answers: ${result.saved_answers}`);
                console.log('✅ Ответы сохранены:', result);

                // Сохраняем в локальной переменной для UI
                if (window.currentQuestionnaireData) {
                    if (!window.currentQuestionnaireData.current_answers) {
                        window.currentQuestionnaireData.current_answers = {};
                    }
                    
                    // Обновляем локальные данные
                    for (const [questionId, answerData] of Object.entries(answers)) {
                        if (answerData && answerData.value && answerData.value.trim() !== '') {
                            window.currentQuestionnaireData.current_answers[questionId] = { value: answerData.value };
                        }
                    }
                }

                // Обновляем список завершенных шагов
                if (window.currentQuestionnaireData) {
                    const currentStep = window.currentQuestionnaireData.current_step;
                    if (!window.currentQuestionnaireData.completed_steps) {
                        window.currentQuestionnaireData.completed_steps = [];
                    }
                    if (!window.currentQuestionnaireData.completed_steps.includes(currentStep)) {
                        window.currentQuestionnaireData.completed_steps.push(currentStep);
                    }
                }

                // Обновляем селектор шагов (может стать доступен новый шаг)
                if (window.bundleData) {
                    updateStepSelector();
                    
                    // Обновляем состояние кнопок навигации
                    const currentStep = window.currentBundleStep || 1;
                    showBundleStep(currentStep); // Это обновит состояние кнопок
                }

                return result;

            } catch (error) {
                console.error('❌ Ошибка сохранения:', error);
                
                // Если токен истёк - показываем форму авторизации
                if (error.message === 'TOKEN_EXPIRED') {
                    console.warn('🔐 Токен истёк, требуется повторная авторизация');
                    alert('Ваша сессия истекла. Пожалуйста, введите токен заново.');
                    
                    // Получаем userInfo и показываем форму
                    const userInfo = HRAddonUtils.getUserInfo(window.iframe);
                    HRAddonUtils.showTokenSetupForm(
                        window.iframe, 
                        userInfo, 
                        async () => {
                            console.log('✅ Токен восстановлен, перезагружаем форму...');
                            location.reload(); // Перезагружаем всю страницу для чистого старта
                        }
                    );
                    return;
                }
                
                throw error;
            }
        }

        /**
         * Использовать новый опросник (продолжить с текущими ответами)
         */
        async function handleUseNewQuestionnaire() {
            const confirmed = confirm(
                'Вы уверены, что хотите продолжить с новым опросником?\n\n' +
                'Текущие ответы будут сохранены в новом опроснике. ' +
                'Это безопасно только если порядок и состав вопросов не изменился.\n\n' +
                'Продолжить?'
            );
            
            if (!confirmed) return;
            
            try {
                // Устанавливаем флаг использования нового опросника
                window.useActualQuestionnaire = true;
                
                // Сохраняем текущие ответы с новым questionnaire_id
                const result = await saveCurrentStep();
                
                if (result.success) {
                    alert('✅ Ответы успешно перенесены в новый опросник!');
                    
                    // Перезагружаем форму для получения актуального bundle
                    location.reload();
                } else if (result.validation_errors && result.error) {
                    alert('Ошибки валидации:\n\n' + result.error);
                } else {
                    throw new Error(result.error || 'Ошибка сохранения');
                }
            } catch (error) {
                console.error('❌ Ошибка переноса в новый опросник:', error);
                const rd = error.responseData;
                if (rd && rd.errors && Object.keys(rd.errors).length) {
                    alert('Ошибки валидации:\n\n' + Object.values(rd.errors).join('\n'));
                } else if (rd && rd.detail) {
                    alert('Ошибка: ' + rd.detail);
                } else {
                    alert('❌ Ошибка: ' + error.message);
                }
            } finally {
                window.useActualQuestionnaire = false;
            }
        }
        
        /**
         * Использовать новый опросник (продолжить с текущими ответами)
         */
        async function handleUseNewQuestionnaire() {
            const confirmed = confirm(
                'Вы уверены, что хотите продолжить с новым опросником?\n\n' +
                'Текущие ответы будут сохранены в новом опроснике. ' +
                'Это безопасно только если порядок и состав вопросов не изменился.\n\n' +
                'Продолжить?'
            );
            
            if (!confirmed) return;
            
            try {
                // Устанавливаем флаг использования нового опросника
                window.useActualQuestionnaire = true;
                
                // Сохраняем текущие ответы с новым questionnaire_id
                const result = await saveCurrentStep();
                
                if (result.success) {
                    alert('✅ Ответы успешно перенесены в новый опросник!');
                    
                    // Перезагружаем форму для получения актуального bundle
                    location.reload();
                } else if (result.validation_errors && result.error) {
                    alert('Ошибки валидации:\n\n' + result.error);
                } else {
                    throw new Error(result.error || 'Ошибка сохранения');
                }
            } catch (error) {
                console.error('❌ Ошибка переноса в новый опросник:', error);
                const rd = error.responseData;
                if (rd && rd.errors && Object.keys(rd.errors).length) {
                    alert('Ошибки валидации:\n\n' + Object.values(rd.errors).join('\n'));
                } else if (rd && rd.detail) {
                    alert('Ошибка: ' + rd.detail);
                } else {
                    alert('❌ Ошибка: ' + error.message);
                }
            } finally {
                window.useActualQuestionnaire = false;
            }
        }
        
        /**
         * Сохранить и закрыть (ОПТИМИЗИРОВАННАЯ ВЕРСИЯ)
         */
        async function saveAndClose() {
            try {
                console.log('💾🔥 === НАЧИНАЕМ СОХРАНЕНИЕ И ЗАКРЫТИЕ ===');
                
                
                console.log('💾 Сохраняем данные перед закрытием...');
                
                // Сохраняем текущий шаг на сервер
                const result = await saveCurrentStep();
                
                console.log('📊 Результат сохранения:', result);
                
                
                if (result.success) {
                    alert('✅ Ответы сохранены успешно!');
                    
                    // Очищаем локальные данные после успешного сохранения
                    if (window.localStorageManager) {
                        window.localStorageManager.clear();
                    }
                    
                    if (typeof iframe !== 'undefined') {
                        iframe.closePopup();
                    } else {
                        window.close();
                    }
                } else if (result.validation_errors && result.error) {
                    alert('Ошибки валидации:\n\n' + result.error);
                } else {
                    throw new Error(result.error || 'Неизвестная ошибка сохранения');
                }
                
            } catch (error) {
                console.error('❌ Ошибка финального сохранения:', error);
                if (error.responseData && error.responseData.errors) {
                    const msg = Object.values(error.responseData.errors).join('\n');
                    alert('Ошибки валидации:\n\n' + msg);
                } else {
                    alert('❌ Ошибка при сохранении ответов: ' + error.message);
                }
            }
        }

        /**
         * Очистить все ответы и начать сначала
         * Перезагружает форму с сервера (без старых ответов загрузится актуальный опросник)
         */
        async function clearAndRestart() {
            const data = window.currentQuestionnaireData;
            const meta = data?.bundle?.meta || {};
            
            // Формируем сообщение в зависимости от того, изменился ли опросник
            let confirmMessage;
            if (meta.questionnaire_changed) {
                confirmMessage = `Вы уверены, что хотите начать с новым опросником?

Старые ответы останутся в базе для истории, но станут недоступны.
Новые ответы будут сохранены в новый опросник.`;
            } else {
                confirmMessage = `Вы уверены, что хотите очистить все ответы и начать сначала?

Старые ответы останутся в базе для истории, но станут недоступны.
Новые ответы будут сохранены при нажатии "Сохранить".`;
            }
            
            const confirmed = confirm(confirmMessage);
            if (!confirmed) return;

            try {
                console.log('🔄 Начинаем сначала - очищаем localStorage и перезагружаем форму...');
                
                // Очищаем локальные данные
                if (window.localStorageManager) {
                    window.localStorageManager.clear();
                }
                
                // Очищаем глобальное состояние
                window.bundleMaxViewedStep = 1;
                localStorage.removeItem('questionnaire_max_viewed_step');
                
                console.log('✅ Локальные данные очищены, перезагружаем страницу с force_new=true...');
                
                // Перезагружаем форму с параметром force_new=true
                const currentUrl = new URL(window.location.href);
                currentUrl.searchParams.set('force_new', 'true');
                window.location.href = currentUrl.toString();
                
            } catch (error) {
                console.error('❌ Ошибка при перезагрузке:', error);
                alert('❌ Ошибка при перезагрузке формы');
            }
        }

        // ========== ОПТИМИЗИРОВАННЫЕ ФУНКЦИИ ДЛЯ БЫСТРОЙ НАВИГАЦИИ ==========

        /**
         * Сохранить ответы текущего шага в LocalStorage (без запроса к серверу)
         */
        function saveCurrentAnswersToLocalStorage() {
            
            const form = document.getElementById('questionnaireForm');
            if (!form) return;

            const answers = {};

            // Собираем ответы текущего шага напрямую из элементов формы
            const formElements = form.querySelectorAll('[name^="question_"]');
            
            for (const element of formElements) {
                const key = element.name;
                const questionId = key.replace('question_', '');
                
                if (element && element.tagName === 'SELECT') {
                    // Для select полей получаем выбранную опцию
                    const selectedIndex = element.selectedIndex;
                    if (selectedIndex > 0) { // проверяем что выбрана не пустая опция
                        const selectedOption = element.options[selectedIndex];
                        
                        // Пробуем разные способы получения GUID
                        let optionGuid = selectedOption.getAttribute('data-guid') || 
                                        selectedOption.dataset.guid || 
                                        null;
                        
                        console.log(`💾 LocalStorage GUID для ${questionId}: "${optionGuid}"`);
                        
                        answers[questionId] = {
                            value: selectedOption.text, // ИСПОЛЬЗУЕМ TEXT вместо VALUE - полный текст!
                            guid: optionGuid // Используем найденный GUID
                        };
                    }
                } else if (element && element.value && element.value.trim() !== '') {
                    // Для остальных полей (input, textarea) берем значение напрямую
                    let value = element.value.trim();

                    // Для date input (type="date") значение уже в ISO формате YYYY-MM-DD
                    if (element.type === 'date' && element.classList && element.classList.contains('date-input')) {
                        console.log(`📅 Дата для вопроса ${questionId}: "${value}" (уже в ISO формате)`);
                    }

                    answers[questionId] = {
                        value: value,
                        guid: null
                    };
                }
            }

            if (Object.keys(answers).length > 0) {
                // Сохраняем в LocalStorage (если доступно)
                if (window.localStorageManager) {
                    window.localStorageManager.saveAnswers(answers);
                    
                    // Добавляем в очередь фонового сохранения
                    if (window.backgroundSaveManager) {
                        window.backgroundSaveManager.queueSave(answers);
                    }
                    
                    console.log('💾 Ответы сохранены локально:', Object.keys(answers));
                } else {
                    // Fallback: сохраняем через старый метод
                    console.log('⚠️ LocalStorage недоступен, используем fallback');
                    saveCurrentStep().catch(console.error);
                }
                
                // Обновляем локальные данные для UI
                if (!window.currentQuestionnaireData.current_answers) {
                    window.currentQuestionnaireData.current_answers = {};
                }
                
                // ИСПРАВЛЕНИЕ: Формируем правильные ключи для current_answers 
                const currentStep = window.currentQuestionnaireData?.current_step || 1;
                const formattedAnswers = {};
                
                // Находим вопрос по questionId для получения правильного questionNumber
                for (const [questionId, answerData] of Object.entries(answers)) {
                    // Ищем question по ID в bundle данных
                    let questionNumber = questionId; // fallback
                    if (window.bundleData?.steps) {
                        for (const step of window.bundleData.steps) {
                            for (const question of step.content) {
                                if (question.id == questionId) {
                                    questionNumber = question.questionNumber;
                                    break;
                                }
                            }
                        }
                    }
                    const properKey = `step_${currentStep}_question_${questionNumber}`;
                    formattedAnswers[properKey] = answerData;
                }
                
                Object.assign(window.currentQuestionnaireData.current_answers, formattedAnswers);
                
                console.log('💾 Ответы сохранены с правильными ключами:', Object.keys(formattedAnswers));
            }
        }

        /**
         * Обновить список доступных шагов на основе заполненных ответов
         */
        function updateAvailableSteps(data) {
            if (!data.questionnaire.steps) return;
            
            const answeredSteps = new Set();
            const allAnswers = data.current_answers || {};
            
            // Проверяем каждый шаг на наличие ответов
            data.questionnaire.steps.forEach((step, stepIndex) => {
                const stepNum = stepIndex + 1;
                let hasAnswers = false;
                
                if (step.questions) {
                    for (const question of step.questions) {
                        const questionId = question.questionNumber || question.id;
                        const answer = allAnswers[questionId];
                        
                        // Считаем шаг отвеченным если есть хотя бы один непустой ответ
                        if (answer !== undefined && answer !== null && answer !== '') {
                            hasAnswers = true;
                            break;
                        }
                    }
                }
                
                if (hasAnswers) {
                    answeredSteps.add(stepNum);
                }
            });
            
            // Обновляем массив заполненных шагов
            data.completed_steps = Array.from(answeredSteps);
            
            console.log(`📋 Заполненные шаги: [${data.completed_steps.join(', ')}], текущий: ${data.current_step}`);
        }

        /**
         * Обновить отображение текущего шага (без перерисовки всей формы)
         */
        function updateStepDisplay() {
            console.log('🔄 updateStepDisplay вызван');
            const data = window.currentQuestionnaireData;
            
            if (!data) {
                console.error('❌ window.currentQuestionnaireData undefined');
                return;
            }
            
            // В bundle режиме шаги хранятся в data.bundle.steps, а не в data.questionnaire.steps
            const steps = data.bundle?.steps || data.questionnaire?.steps;
            
            if (!steps) {
                console.error('❌ Шаги не найдены ни в bundle.steps, ни в questionnaire.steps');
                console.log('📋 Структура data:', {
                    hasBundle: !!data.bundle,
                    hasBundleSteps: !!(data.bundle && data.bundle.steps),
                    hasQuestionnaire: !!data.questionnaire,
                    hasQuestionnaireSteps: !!(data.questionnaire && data.questionnaire.steps)
                });
                return;
            }
            
            console.log(`📋 Данные: current_step=${data.current_step}, всего шагов=${steps.length}`);
            
            const currentStepIndex = data.current_step - 1;
            const currentStep = steps[currentStepIndex];
            
            if (!currentStep) {
                console.warn(`⚠️ Шаг ${data.current_step} не найден (индекс ${currentStepIndex})`);
                return;
            }

            // Обновляем контейнер с вопросами
            const questionsContainer = document.querySelector('.questions-container');
            if (questionsContainer) {
                // В bundle режиме используем generateBundleQuestionnaireSteps
                if (window.bundleMode && data.bundle) {
                    questionsContainer.innerHTML = generateBundleQuestionnaireSteps(data.bundle, data.current_answers);
                } else {
                    questionsContainer.innerHTML = generateQuestionnaireSteps(data);
                }
            }

            // Обновляем список доступных шагов на основе ответов
            updateAvailableSteps(data);
            
            // Обновляем селектор шагов - полностью перегенерируем опции
            const stepSelector = document.getElementById('stepSelector');
            if (stepSelector) {
                // В bundle режиме используем generateBundleStepSelector
                if (window.bundleMode && data.bundle) {
                    stepSelector.innerHTML = generateBundleStepSelector(data.bundle);
                } else {
                    stepSelector.innerHTML = generateStepSelector(data);
                }
                stepSelector.value = data.current_step;
            }

            // Обновляем состояние кнопок
            updateNavigationButtons();
            
            // Обработчики зависимостей настраиваются автоматически в handleBundleSelectChange
            
            console.log(`🔄 Отображение обновлено для шага ${data.current_step}`);

            // Date inputs теперь используют нативный HTML5 date picker - дополнительная обработка не нужна
            // Браузер сам откроет календарь и отформатирует дату
        }

        /**
         * Обновить состояние кнопок навигации
         */
        function updateNavigationButtons() {
            const data = window.currentQuestionnaireData;
            const prevBtn = document.querySelector('button[onclick="previousStep()"]');
            const nextBtn = document.querySelector('button[onclick="nextStep()"]');
            
            if (prevBtn) {
                prevBtn.disabled = data.current_step <= 1;
            }
            
            if (nextBtn) {
                nextBtn.disabled = data.current_step >= (data.questionnaire.steps?.length || 1);
            }
        }

        // ------------------ Date helpers ------------------
        // Преобразует ISO (YYYY-MM-DD) или другие варианты в display dd.mm.yyyy
        function formatDateForDisplay(value) {
            if (!value) return '';
            try {
                // Если уже в формате dd.mm.yyyy, вернем как есть
                if (/^\d{2}\.\d{2}\.\d{4}$/.test(value)) return value;

                // Попробуем распознать как YYYY-MM-DD
                const isoMatch = value.match(/^(\d{4})-(\d{2})-(\d{2})/);
                if (isoMatch) {
                    return `${isoMatch[3]}.${isoMatch[2]}.${isoMatch[1]}`;
                }

                // Попробуем создать Date и отформатировать
                const d = new Date(value);
                if (!isNaN(d.getTime())) {
                    const dd = String(d.getDate()).padStart(2, '0');
                    const mm = String(d.getMonth() + 1).padStart(2, '0');
                    const yyyy = d.getFullYear();
                    return `${dd}.${mm}.${yyyy}`;
                }
            } catch (e) {
                console.warn('formatDateForDisplay failed for', value, e);
            }
            return value;
        }

        // Преобразует display dd.mm.yyyy в ISO YYYY-MM-DD
        function parseDisplayDateToIso(display) {
            if (!display) return '';
            const m = display.match(/^(\d{2})\.(\d{2})\.(\d{4})$/);
            if (m) {
                return `${m[3]}-${m[2]}-${m[1]}`;
            }
            // Попробуем распознать другие форматы
            const d = new Date(display);
            if (!isNaN(d.getTime())) {
                const yyyy = d.getFullYear();
                const mm = String(d.getMonth() + 1).padStart(2, '0');
                const dd = String(d.getDate()).padStart(2, '0');
                return `${yyyy}-${mm}-${dd}`;
            }
            return display; // fallback
        }


        // ============================================================
        // SECTION 6: DEPENDENCIES & FILTERING
        // ============================================================

        /**
         * Тестовое создание карточки (временно для проверки)
         */
        async function testCardCreation(tokenData) {
            const testButton = document.getElementById('testCreateCard');
            
            try {
                testButton.innerHTML = '<span class="loading"></span>Создаем...';
                testButton.disabled = true;
                
                // TODO: Здесь будет реальный API для создания карточки
                console.log('🧪 Тестовое создание карточки...');
                
                // Симуляция API запроса
                await new Promise(resolve => setTimeout(resolve, 2000));
                
                // Показываем успех
                testButton.innerHTML = '✅ Карточка создана!';
                testButton.className = 'btn text-success';
                
                setTimeout(() => {
                    iframe.closePopup();
                }, 2000);
                
            } catch (error) {
                console.error('❌ Ошибка создания карточки:', error);
                testButton.innerHTML = '❌ Ошибка создания';
                testButton.className = 'btn btn-danger';
                
                setTimeout(() => {
                    testButton.innerHTML = '🧪 Тест создания карточки';
                    testButton.className = 'btn btn-primary';
                    testButton.disabled = false;
                }, 3000);
            }
        }

        // ========== УНИВЕРСАЛЬНЫЕ ФУНКЦИИ ДЛЯ ДИНАМИЧЕСКИХ SELECT ПОЛЕЙ ==========

        /**
         * Универсальная загрузка опций для select поля с SQL источником
         */
        async function loadSelectOptions(questionId, questionData, filterValue = null, filterType = 'parent_value') {
            try {
                console.log(`🔄 Загружаем опции для вопроса ${questionId} из локального bundle${filterValue ? ` с фильтром "${filterValue}" (тип: ${filterType})` : ''}`);
                
                // Получаем опции из bundle вместо API вызова
                const bundleOptions = window.currentQuestionnaireData?.preloaded_options || {};
                const sourceCode = questionData.source;
                
                console.log(`🔍 Поиск опций для source "${sourceCode}" в bundle...`);
                console.log(`📦 Доступные sources:`, Object.keys(bundleOptions));
                
                if (!bundleOptions[sourceCode]) {
                    console.warn(`⚠️ Source "${sourceCode}" не найден в bundle!`);
                    return [];
                }
                
                let allOptions = bundleOptions[sourceCode];
                console.log(`� Всего опций в source "${sourceCode}": ${allOptions.length}`);
                
                // Применяем фильтр если указан
                let filteredOptions = allOptions;
                
                if (filterValue) {
                    console.log(`🔍 Фильтруем опции по ${filterType} = "${filterValue}"`);
                    console.log(`🔍 Всего опций до фильтрации: ${allOptions.length}`);
                    
                    // ТОЧКА ОСТАНОВА ДЛЯ ОТЛАДКИ ФИЛЬТРАЦИИ
                    
                    
                    // Показываем первые несколько опций ДО фильтрации
                    console.log(`🔍 ПРИМЕРЫ ОПЦИЙ ДО ФИЛЬТРАЦИИ:`);
                    allOptions.slice(0, 5).forEach((option, i) => {
                        console.log(`  ${i+1}. value: "${option.value}", parent_value: "${option.parent_value}", parent_guid: "${option.parent_guid}"`);
                    });
                    
                    filteredOptions = allOptions.filter(option => {
                        // Фильтруем по выбранному полю (parent_guid или parent_value)
                        const fieldValue = filterType === 'parent_guid' ? option.parent_guid : option.parent_value;
                        const matches = fieldValue === filterValue;
                        
                        console.log(`  🔍 Проверяем: "${option.value}" | ${filterType}: "${fieldValue}" | искомое: "${filterValue}" | совпадает: ${matches}`);
                        
                        return matches;
                    });
                    
                    console.log(`🎯 После фильтрации осталось ${filteredOptions.length} опций`);
                } else {
                    console.log(`📝 Фильтр не указан, возвращаем все ${allOptions.length} опций`);
                    
                    // Показываем примеры всех опций
                    console.log(`📝 ПРИМЕРЫ ВСЕХ ОПЦИЙ (без фильтра):`);
                    allOptions.slice(0, 5).forEach((option, i) => {
                        console.log(`  ${i+1}. value: "${option.value}", parent_value: "${option.parent_value}"`);
                    });
                }
                
                // Убираем дубликаты по value (в случае если в bundle есть дублирующиеся записи)
                const uniqueOptions = [];
                const seenValues = new Set();
                
                for (const option of filteredOptions) {
                    const optionValue = option.value;
                    if (!seenValues.has(optionValue)) {
                        seenValues.add(optionValue);
                        uniqueOptions.push(option);
                    } else {
                        console.log(`🚫 Убираем дубликат: "${optionValue}"`);
                    }
                }
                
                console.log(`🧹 После дедупликации осталось ${uniqueOptions.length} уникальных опций`);
                
                // ОТЛАДКА: Проверяем формат первых опций
                if (uniqueOptions.length > 0) {
                    console.log('🔍 ПЕРВЫЕ 3 УНИКАЛЬНЫЕ ОПЦИИ:');
                    uniqueOptions.slice(0, 3).forEach((option, index) => {
                        console.log(`  Опция ${index + 1}:`);
                        console.log(`    - value: "${option.value}"`);
                        console.log(`    - parent_value: "${option.parent_value}"`);
                        console.log(`    - parent_guid: "${option.parent_guid}"`);
                        console.log(`    - guid: "${option.guid}"`);
                    });
                } else {
                    console.warn('⚠️ После дедупликации опции не найдены');
                }
                
                return uniqueOptions;
                
            } catch (error) {
                console.error(`❌ Ошибка загрузки опций для вопроса ${questionId}:`, error);
                return [];
            }
        }

        /**
         * Обновить опции select поля
         */
        function updateSelectField(selectElement, options, currentAnswer = {}) {
            if (!selectElement) return;
            
            console.log('🔧 === СОЗДАНИЕ OPTION ЭЛЕМЕНТОВ ===');
            console.log(`  - selectElement.id: ${selectElement.id}`);
            console.log(`  - количество опций: ${options.length}`);
            console.log(`  - currentAnswer:`, currentAnswer);
            console.log(`  - currentAnswer.value: "${currentAnswer.value || ''}"`);
            console.log(`  - currentAnswer.guid: "${currentAnswer.guid || ''}"`);
            
            
            
            let selectOptions = '<option value="">Выберите...</option>';
            
            options.forEach((option, index) => {
                // Используем только value как значение для сохранения
                const optionValue = option.value;
                const optionDisplay = option.value;
                const optionGuid = option.guid || ''; // ДОБАВЛЯЕМ GUID!
                
                // ИСПРАВЛЕНИЕ: Учитываем и значение, и GUID при выборе
                const isSelected = (
                    (currentAnswer.value && currentAnswer.value === optionValue) ||
                    (currentAnswer.guid && currentAnswer.guid === optionGuid && optionGuid !== '')
                ) ? 'selected' : '';
                
                console.log(`  Опция ${index + 1}:`);
                console.log(`    - исходное option.value: "${option.value}"`);
                console.log(`    - исходное option.value: "${option.value}"`);
                console.log(`    - исходное option.guid: "${option.guid}"`);
                console.log(`    - результат optionValue: "${optionValue}"`);
                console.log(`    - результат optionDisplay: "${optionDisplay}"`);
                console.log(`    - результат optionGuid: "${optionGuid}"`);
                
                // ИСПРАВЛЕНИЕ: Добавляем data-guid атрибут!
                selectOptions += `<option value="${optionValue}" data-guid="${optionGuid}" ${isSelected}>${optionDisplay}</option>`;
            });
            
            console.log('📝 Готовый HTML для select:', selectOptions);
                        
            selectElement.innerHTML = selectOptions;
            
            console.log('✅ Options установлены в select элемент');
        }

        // ============================================================
        // SECTION 3: UI RENDERING & DISPLAY
        // ============================================================

        /**
         * Безопасное HTML-экранирование для атрибутов (стандартный подход)
         * Использует HTML-сущности для корректного отображения специальных символов
         */
        function escapeHtml(text) {
            if (!text) return '';
            return String(text)
                .replace(/&/g, '&amp;')
                .replace(/</g, '&lt;')
                .replace(/>/g, '&gt;')
                .replace(/"/g, '&quot;')
                .replace(/'/g, '&#39;');
        }

        /**
         * Настроить обработчики зависимостей для всех полей
         */
        // setupDependentFieldHandlers удалена - теперь используем handleBundleSelectChange

        /**
         * Отображение сообщения об ошибке
         */
        function showErrorMessage(message) {
            const content = document.getElementById('hrQuestionnaireContent');
            
            content.innerHTML = `
                <div class="text-center" style="padding: 20px;">
                    <h3 class="text-danger" style="margin: 0 0 12px 0; font-size: 16px;">
                        ❌ Ошибка
                    </h3>
                    <p style="margin: 0 0 16px 0; font-size: 13px;">
                        ${message}
                    </p>
                    <button onclick="iframe.closePopup()" class="btn btn-secondary">
                        Закрыть
                    </button>
                </div>
            `;
        }

        // ========== BUNDLE РЕЖИМ - ФУНКЦИИ ДЛЯ МГНОВЕННОЙ НАВИГАЦИИ ==========

        // ============================================================
        // SECTION 4: NAVIGATION & STEP MANAGEMENT
        // ============================================================

        /**
         * Определение последнего заполненного шага
         */
        function getLastFilledStep(bundle, currentAnswers) {
            let lastFilledStep = 0;
            
            for (let stepIndex = 0; stepIndex < bundle.steps.length; stepIndex++) {
                const stepNum = stepIndex + 1;
                const step = bundle.steps[stepIndex];
                let stepIsCompleted = true;
                
                // Проверяем все обязательные вопросы шага
                for (const question of step.questions) {
                    if (question.required) {
                        const answerKey = `step_${stepNum}_question_${question.questionNumber}`;
                        const currentAnswer = currentAnswers[answerKey];
                        
                        if (!currentAnswer || !currentAnswer.value) {
                            stepIsCompleted = false;
                            break;
                        }
                    }
                }
                
                if (stepIsCompleted) {
                    lastFilledStep = stepNum;
                } else {
                    // Если нашли первый незаполненный шаг, прекращаем поиск
                    break;
                }
            }
            
            return lastFilledStep;
        }
        
        /**
         * НОВАЯ ЦЕНТРАЛИЗОВАННАЯ СИСТЕМА УПРАВЛЕНИЯ ДОСТУПНОСТЬЮ ШАГОВ
         * 
         * Концепция: отслеживаем максимально просмотренный шаг
         * Доступность: можно переходить к любому шагу от 1 до максимально просмотренного
         */
        
        /**
         * Получить максимально просмотренный шаг 
         * ПРИОРИТЕТ: 1) Глобальная переменная (если установлена), 2) localStorage (fallback)
         */
        function getMaxViewedStep() {
            // Сначала проверяем глобальную переменную (устанавливается при загрузке с бэкенда)
            if (window.bundleMaxViewedStep !== undefined) {
                return window.bundleMaxViewedStep;
            }
            
            // Fallback: localStorage (для обратной совместимости)
            const saved = localStorage.getItem('questionnaire_max_viewed_step');
            const defaultValue = saved ? parseInt(saved) : 1; // ПО УМОЛЧАНИЮ 1-й шаг
            console.log(`📊 getMaxViewedStep(): используем localStorage fallback = ${defaultValue}`);
            return defaultValue;
        }
        
        /**
         * Установить новый максимально просмотренный шаг
         */
        function setMaxViewedStep(stepNumber) {
            const current = getMaxViewedStep();
            const newMax = Math.max(current, stepNumber);
            
            // Обновляем глобальную переменную
            window.bundleMaxViewedStep = newMax;
            
            // Обновляем localStorage для совместимости
            localStorage.setItem('questionnaire_max_viewed_step', newMax.toString());
            
            console.log(`📊 Максимально просмотренный шаг обновлен: ${current} → ${newMax}`);
            return newMax;
        }
        
        /**
         * Проверить доступность шага для навигации
         */
        function isStepAccessible(stepNumber, totalSteps) {
            const maxViewed = getMaxViewedStep();
            const isAccessible = stepNumber >= 1 && stepNumber <= maxViewed && stepNumber <= totalSteps;
            
            if (!isAccessible) {
                console.log(`🔒 Шаг ${stepNumber} недоступен. Максимально просмотренный: ${maxViewed}, всего шагов: ${totalSteps}`);
            }
            
            return isAccessible;
        }
        
        /**
         * Проверить можно ли перейти к следующему шагу
         */
        function canGoToNextStep(currentStep, totalSteps) {
            const nextStep = currentStep + 1;
            
            // ПРОСТАЯ ЛОГИКА: можно перейти если следующий шаг существует
            const canGo = nextStep <= totalSteps;
            
            console.log(`🔍 Проверка доступности следующего шага: текущий=${currentStep}, следующий=${nextStep}, всего=${totalSteps}, можно=${canGo}`);
            
            return canGo;
        }
        
        /**
         * Проверить заполнен ли текущий шаг (все обязательные поля)
         */
        function isCurrentStepCompleted(stepNumber) {
            const bundle = window.bundleData;
            if (!bundle || stepNumber < 1 || stepNumber > bundle.steps.length) return false;
            
            const step = bundle.steps[stepNumber - 1];
            const currentAnswers = window.currentQuestionnaireData?.current_answers || {};
            
            // Проверяем все обязательные вопросы шага
            for (const question of step.questions) {
                if (question.required) {
                    const answerKey = `step_${stepNumber}_question_${question.questionNumber}`;
                    const currentAnswer = currentAnswers[answerKey];
                    
                    if (!currentAnswer || !currentAnswer.value) {
                        return false; // Есть незаполненное обязательное поле
                    }
                }
            }
            
            return true; // Все обязательные поля заполнены
        }
        
        /**
         * Получить список доступных для навигации шагов
         */
        function getAccessibleSteps(totalSteps) {
            console.log(`📋 DEBUG-7: getAccessibleSteps вызвана с totalSteps=${totalSteps}`);
            
            
            const maxViewed = getMaxViewedStep();
            const accessibleSteps = [];
            
            console.log(`📋 DEBUG-7a: maxViewed=${maxViewed}, будем проверять шаги 1-${Math.min(maxViewed, totalSteps)}`);
            
            for (let i = 1; i <= Math.min(maxViewed, totalSteps); i++) {
                // Добавляем шаг только если он НЕ должен быть пропущен
                const skipResult = shouldSkipStep(i);
                console.log(`📋 DEBUG-7b: Шаг ${i} shouldSkipStep=${skipResult}`);
                
                if (!skipResult) {
                    accessibleSteps.push(i);
                } else {
                    console.log(`🚫 [SKIP] Шаг ${i} пропущен из селектора`);
                }
            }
            
            console.log(`📋 [SKIP] Доступные шаги после применения пропусков: [${accessibleSteps.join(', ')}]`);
            return accessibleSteps;
        }

        /**
         * === СИСТЕМА ПРОПУСКА ШАГОВ ===
         * Проверяет должен ли шаг быть пропущен на основе условий skip_conditions
         */
        function shouldSkipStep(stepNum) {
            console.log(`🔍 DEBUG-2: shouldSkipStep вызвана для шага ${stepNum}`);
            
            
            // Если нет данных о пропусках, не пропускаем
            if (!window.bundleSkipData) {
                console.log(`❌ DEBUG-2a: Нет window.bundleSkipData для шага ${stepNum}`);
                return false;
            }
            
            // Находим данные для этого шага
            const stepData = window.bundleSkipData.find(s => s.step_num === stepNum);
            if (!stepData || !stepData.skip_conditions || stepData.skip_conditions.length === 0) {
                console.log(`⚪ DEBUG-2b: Шаг ${stepNum} без условий пропуска`);
                return false;
            }
            
            console.log(`🔍 [SKIP] Проверяем условия пропуска для шага ${stepNum}:`, stepData.skip_conditions);
            
            // Проверяем каждое условие пропуска
            for (const condition of stepData.skip_conditions) {
                if (evaluateSkipCondition(condition)) {
                    console.log(`🚫 [SKIP] Шаг ${stepNum} должен быть пропущен по условию:`, condition);
                    return true;
                }
            }
            
            console.log(`✅ [SKIP] Шаг ${stepNum} НЕ пропускается`);
            return false;
        }
        
        /**
         * Проверяет одно условие пропуска
         */
        function evaluateSkipCondition(condition) {
            console.log(`🎯 DEBUG-3: evaluateSkipCondition вызвана с:`, condition);
            
            
            const { question_id, operator, expected_values } = condition;
            
            // Получаем текущее значение вопроса из ответов пользователя
            const currentValue = getCurrentAnswerValue(question_id);
            
            console.log(`🎯 [SKIP] Проверяем: вопрос ${question_id}, текущее значение="${currentValue}", ожидаемые значения=[${expected_values.join(', ')}], оператор=${operator}`);
            
            if (currentValue === null || currentValue === undefined) {
                console.log(`⚠️ [SKIP] Нет ответа для вопроса ${question_id}, условие не выполнено`);
                return false;
            }
            
            // Логика пропуска: если ответ НЕ в списке expected_values, то пропускаем
            switch (operator) {
                case 'in':
                    const shouldSkip = !expected_values.includes(currentValue);
                    console.log(`📋 [SKIP] Оператор "in": ответ "${currentValue}" ${shouldSkip ? 'НЕ входит' : 'входит'} в [${expected_values.join(', ')}] => ${shouldSkip ? 'ПРОПУСКАЕМ' : 'НЕ пропускаем'}`);
                    return shouldSkip;
                default:
                    console.warn(`⚠️ [SKIP] Неизвестный оператор: ${operator}`);
                    return false;
            }
        }
        
        /**
         * Получает текущий ответ пользователя на вопрос
         */
        function getCurrentAnswerValue(questionId) {
            console.log(`🔍 DEBUG-4: getCurrentAnswerValue для вопроса ${questionId}`);
            
            
            // Пробуем получить из текущих ответов bundle режима
            if (window.bundleCurrentAnswers && window.bundleCurrentAnswers[questionId]) {
                console.log(`✅ DEBUG-4a: Найден ответ в bundleCurrentAnswers:`, window.bundleCurrentAnswers[questionId]);
                return window.bundleCurrentAnswers[questionId];
            }
            
            // Пробуем получить из элемента формы
            const element = document.querySelector(`[data-question-id="${questionId}"]`) || 
                          document.querySelector(`input[name="question_${questionId}"]`) ||
                          document.querySelector(`select[name="question_${questionId}"]`) ||
                          document.querySelector(`textarea[name="question_${questionId}"]`);
            
            console.log(`🔍 DEBUG-4b: Найден элемент DOM:`, element);
            
            if (element) {
                let value;
                if (element.type === 'radio') {
                    const checkedRadio = document.querySelector(`input[name="question_${questionId}"]:checked`);
                    value = checkedRadio ? checkedRadio.value : null;
                } else if (element.type === 'checkbox') {
                    // Для boolean checkbox (одиночный) возвращаем true/false в зависимости от состояния
                    if (element.name === element.id) { // Это одиночный boolean checkbox
                        value = element.checked ? 'true' : 'false';
                    } else { // Это множественный checkbox
                        const checkedBoxes = document.querySelectorAll(`input[name="question_${questionId}"]:checked`);
                        value = checkedBoxes.length > 0 ? Array.from(checkedBoxes).map(cb => cb.value) : null;
                    }
                } else if (element.tagName === 'SELECT') {
                    // Для SELECT используем data-original если есть, иначе value
                    const selectedOption = element.options[element.selectedIndex];
                    if (selectedOption) {
                        value = selectedOption.getAttribute('data-original') || selectedOption.value;
                    } else {
                        value = null;
                    }
                } else if (element.getAttribute('list')) {
                    // Для input с datalist используем введенное значение
                    value = element.value || null;
                    // Пытаемся найти соответствующую option для получения data-original
                    if (value) {
                        const datalistId = element.getAttribute('list');
                        const datalist = document.getElementById(datalistId);
                        if (datalist) {
                            const matchingOption = Array.from(datalist.options).find(opt => opt.value === value);
                            if (matchingOption) {
                                value = matchingOption.getAttribute('data-original') || value;
                            }
                        }
                    }
                } else {
                    value = element.value || null;
                }
                console.log(`📝 DEBUG-4c: Значение из DOM:`, value);
                return value;
            }
            
            console.log(`❌ DEBUG-4d: Не найдено значение для вопроса ${questionId}`);
            return null;
        }
        
        /**
         * Универсальная функция для отслеживания изменений всех полей формы
         */
        function setupAnswerTracking() {
            console.log('🎯 [SKIP] Настройка отслеживания ответов для системы пропуска');
            
            // Добавляем обработчики для всех существующих полей
            document.addEventListener('change', function(event) {
                const target = event.target;
                
                // Проверяем, является ли это поле вопроса анкеты
                if (target.name && target.name.startsWith('question_')) {
                    const questionId = target.name.replace('question_', '');
                    let value = null;
                    
                    if (target.type === 'radio') {
                        value = target.value;
                    } else if (target.type === 'checkbox') {
                        // Для boolean checkbox (одиночный) сохраняем true/false
                        if (target.name === target.id) { // Это одиночный boolean checkbox
                            value = target.checked ? 'true' : 'false';
                        } else { // Это множественный checkbox
                            const checkedBoxes = document.querySelectorAll(`input[name="${target.name}"]:checked`);
                            value = checkedBoxes.length > 0 ? Array.from(checkedBoxes).map(cb => cb.value) : null;
                        }
                    } else if (target.tagName === 'SELECT') {
                        const selectedOption = target.options[target.selectedIndex];
                        // Используем data-original если есть, иначе value (НЕ text!)
                        value = selectedOption ? (selectedOption.getAttribute('data-original') || selectedOption.value) : target.value;
                    } else if (target.getAttribute('list')) {
                        // Для input с datalist используем введенное значение
                        value = target.value;
                        // Пытаемся найти соответствующую option для получения data-original
                        if (value) {
                            const datalistId = target.getAttribute('list');
                            const datalist = document.getElementById(datalistId);
                            if (datalist) {
                                const matchingOption = Array.from(datalist.options).find(opt => opt.value === value);
                                if (matchingOption) {
                                    value = matchingOption.getAttribute('data-original') || value;
                                }
                            }
                        }
                    } else {
                        value = target.value;
                    }
                    
                    // Сохраняем ответ
                    if (window.bundleCurrentAnswers && value !== null) {
                        window.bundleCurrentAnswers[questionId] = value;
                        console.log(`🎯 DEBUG-5: Сохранен ответ: вопрос ${questionId} = "${value}"`);
                        
                        
                        // Пересчитываем доступные шаги
                        setTimeout(() => {
                            console.log(`🔄 DEBUG-6: Вызываем updateStepSelector после ответа на вопрос ${questionId}`);
                            updateStepSelector();
                        }, 100); // Небольшая задержка чтобы DOM успел обновиться
                    }
                }
            });
        }

        // СОВМЕСТИМОСТЬ: оставляем старые функции для обратной совместимости
        function getLastEditedStep() {
            return getMaxViewedStep();
        }
        
        function setLastEditedStep(stepNum) {
            setMaxViewedStep(stepNum);
        }

        /**
         * Генерация шагов анкеты в bundle режиме
         */
        function generateBundleQuestionnaireSteps(bundle, currentAnswers) {
            let stepsHtml = '';
            
            // Генерируем ВСЕ шаги - видимость контролируется через CSS display
            bundle.steps.forEach((step, stepIndex) => {
                const stepNum = stepIndex + 1;  // Порядковый номер для навигации и UI
                const stepId = step.step_num;   // ID шага из БД для ключей ответов
                
                // Определяем какой шаг показать по умолчанию (последний просмотренный)
                const maxViewed = getMaxViewedStep();
                const isCurrentStep = stepNum === Math.min(maxViewed, bundle.steps.length);
                
                console.log(`📊 BUNDLE: Генерируем шаг ${stepNum} (step_num=${stepId}), показать по умолчанию: ${isCurrentStep}`);
                
                let questionsHtml = '';
                
                // Используем вопросы из текущего шага
                const stepQuestions = step.questions || [];
                
                stepQuestions.forEach(question => {
                    questionsHtml += generateBundleQuestion(question, currentAnswers, bundle.preloaded_options, stepId);
                });
                
                stepsHtml += `
                    <div id="step_${stepNum}" class="step-content" style="display: ${isCurrentStep ? 'block' : 'none'};">
                        <div class="step-questions">
                            ${questionsHtml}
                        </div>
                    </div>
                `;
            });
            
            return stepsHtml;
        }

        /**
         * ФИЛЬТРАЦИЯ ЗАВИСИМЫХ ПОЛЕЙ ПРИ ПЕРЕХОДЕ К ШАГУ
         * Проверяет все SELECT вопросы на текущем шаге и фильтрует их если они зависимые
         */
        function applyStepDependencyFilters(stepNumber) {
            console.log(`🔍 ФИЛЬТР ШАГА: Применяем фильтры для шага ${stepNumber}`);
            
            const data = window.currentQuestionnaireData;
            if (!data || !data.bundle || !data.bundle.steps) {
                console.log(`❌ ФИЛЬТР ШАГА: Нет данных bundle.steps`);
                return;
            }
            
            // Находим вопросы текущего шага по индексу массива (1-based stepNumber -> 0-based array)
            const currentStep = data.bundle.steps[stepNumber - 1];
            
            if (!currentStep || !currentStep.questions) {
                console.log(`❌ ФИЛЬТР ШАГА: Не найден шаг ${stepNumber} (индекс ${stepNumber - 1}) или нет вопросов`);
                return;
            }
            
            console.log(`🔍 ФИЛЬТР ШАГА: На шаге ${stepNumber} найдено ${currentStep.questions.length} вопросов`);
            
            // Проверяем каждый вопрос на зависимости
            currentStep.questions.forEach(question => {
                // Проверяем есть ли зависимости у вопроса (только новый формат)
                const hasDependencies = question.dependencies && question.dependencies.length > 0;
                const dependsOnQuestionId = hasDependencies ? question.dependencies[0].depends_on_question_id : null;
                
                console.log(`� ФИЛЬТР ШАГА: Проверяем вопрос ${question.id} (${question.text}): type=${question.type}, зависит_от=${dependsOnQuestionId}`);
                
                // Обрабатываем зависимые поля: SELECT или INPUT с datalist (custom_select)
                if (hasDependencies && (question.type === 'select' || question.custom_select)) {
                    console.log(`🔗 ФИЛЬТР ШАГА: Вопрос ${question.id} (${question.text}) зависит от вопроса ${dependsOnQuestionId}`);
                    
                    const fieldElement = document.getElementById(`question_${question.questionNumber}`);
                    if (!fieldElement) {
                        console.warn(`❌ ФИЛЬТР ШАГА: Не найден элемент question_${question.questionNumber}`);
                        return;
                    }
                    
                    // Определяем тип поля
                    const datalistId = fieldElement.getAttribute('list');
                    const isDatalist = !!datalistId;
                    
                    console.log(`🔍 ФИЛЬТР ШАГА: Тип поля: ${isDatalist ? 'INPUT с datalist' : 'SELECT'}`);
                    
                    // Для datalist используем fieldElement, для select - selectElement
                    const selectElement = fieldElement;
                    
                    // Получаем исходные опции
                    const questionOptionsKey = `question_${question.questionNumber}`;
                    const sourceOptionsKey = question.source;
                    let options = data.bundle.preloaded_options[questionOptionsKey] || [];
                    if (options.length === 0 && sourceOptionsKey) {
                        options = data.bundle.preloaded_options[sourceOptionsKey] || [];
                    }
                    debugger;
                    console.log(`🔗 ФИЛЬТР ШАГА: Исходных опций: ${options.length}`);
                    
                    // 💾 СОХРАНЯЕМ ТЕКУЩИЙ ВЫБОР ПЕРЕД ФИЛЬТРАЦИЕЙ
                    const currentlySelectedValue = selectElement.value;
                    // Для INPUT с datalist selectedOptions может быть undefined
                    const currentlySelectedOption = selectElement.selectedOptions ? selectElement.selectedOptions[0] : null;
                    const currentlySelectedGuid = currentlySelectedOption ? currentlySelectedOption.getAttribute('data-guid') : null;
                    
                    console.log(`💾 СОХРАНИЛИ: текущий выбор value="${currentlySelectedValue}", guid="${currentlySelectedGuid}"`);
                    
                    // Применяем фильтрацию
                    const filteredOptions = applyDependencyFilter(question, options, data.current_answers, stepNumber);
                    
                    console.log(`🔗 ФИЛЬТР ШАГА: После фильтрации: ${filteredOptions.length} опций`);
                    
                    // Проверяем, есть ли сохраненное значение в отфильтрованном списке
                    let savedValueExists = false;
                    if (currentlySelectedValue) {
                        savedValueExists = filteredOptions.some(option => {
                            // Проверяем совпадение по GUID (приоритет) или по значению
                            const matchByGuid = currentlySelectedGuid && option.guid && 
                                              currentlySelectedGuid === option.guid;
                            const matchByValue = option.value === currentlySelectedValue;
                            
                            return matchByGuid || matchByValue;
                        });
                    }
                    
                    console.log(`🔍 ПРОВЕРКА: сохраненное значение "${currentlySelectedValue}" ${savedValueExists ? 'НАЙДЕНО' : 'НЕ НАЙДЕНО'} в отфильтрованном списке`);
                    
                    // Обновляем опции в зависимости от типа поля
                    if (isDatalist) {
                        // Для datalist обновляем datalist элемент используя DOM API
                        const datalist = document.getElementById(datalistId);
                        if (datalist) {
                            datalist.innerHTML = '';
                            
                            filteredOptions.forEach(option => {
                                const opt = document.createElement('option');
                                opt.value = option.value;
                                opt.setAttribute('data-guid', option.guid || '');
                                opt.setAttribute('data-original', option.value);
                                datalist.appendChild(opt);
                            });
                            
                            // Проверяем сохраненное значение
                            // 🔥 ИСПРАВЛЕНО: НЕ ОЧИЩАЕМ поле если там уже есть значение!
                            // Только обновляем datalist опции. Пользователь может ввести кастомное значение.
                            if (savedValueExists) {
                                console.log(`✅ СОХРАНЕН: выбор для datalist вопроса ${question.questionNumber}: "${currentlySelectedValue}"`);
                            } else if (currentlySelectedValue) {
                                console.log(`⚠️ ВНИМАНИЕ: значение "${currentlySelectedValue}" не найдено в отфильтрованном списке, но СОХРАНЯЕМ его (может быть кастомный ввод)`);
                                // НЕ очищаем selectElement.value - оставляем как есть!
                            }
                        }
                    } else {
                        // Для select перестраиваем options
                        selectElement.innerHTML = '<option value="">Выберите...</option>';
                        
                        filteredOptions.forEach(option => {
                            const fullValue = option.value;
                            const optionGuid = option.guid || '';
                            
                            // 🎯 ВОССТАНАВЛИВАЕМ ВЫБОР ЕСЛИ ОН ЕСТЬ В СПИСКЕ
                            let isSelected = false;
                            if (savedValueExists && currentlySelectedValue) {
                                // Проверяем совпадение по GUID (приоритет) или по значению
                                const matchByGuid = currentlySelectedGuid && optionGuid && 
                                                  currentlySelectedGuid === optionGuid;
                                const matchByValue = fullValue === currentlySelectedValue;
                                
                                isSelected = matchByGuid || matchByValue;
                            }
                            
                            const selectedAttr = isSelected ? 'selected' : '';
                            selectElement.innerHTML += `<option value="${fullValue}" data-guid="${optionGuid}" ${selectedAttr}>${fullValue}</option>`;
                            
                            if (isSelected) {
                                console.log(`✅ ВОССТАНОВИЛИ: выбор для вопроса ${question.questionNumber}: "${fullValue}" (guid: ${optionGuid})`);
                            }
                        });
                        
                        // 🔄 ПРОВЕРЯЕМ ИТОГОВОЕ СОСТОЯНИЕ
                        if (!savedValueExists && currentlySelectedValue) {
                            console.log(`⚠️ СБРОШЕН: выбор для вопроса ${question.questionNumber}, значение "${currentlySelectedValue}" не найдено в отфильтрованном списке`);
                        }
                    }
                }
            });
        }

        /**
         * ЦЕНТРАЛИЗОВАННАЯ ФУНКЦИЯ ФИЛЬТРАЦИИ ОПЦИЙ ПО ЗАВИСИМОСТЯМ
         * Применяет фильтр для зависимых полей на основе ответов родительских вопросов
         */
        function applyDependencyFilter(question, options, currentAnswers, stepNum) {
            console.log(`� ФИЛЬТР: Проверяем зависимость для вопроса ${question.id}, опций: ${options.length}`);
            
            // Проверяем есть ли зависимости у вопроса
            const hasDependencies = question.dependencies && question.dependencies.length > 0;
            if (!hasDependencies) {
                console.log(`🔍 ФИЛЬТР: Вопрос ${question.id} (questionNumber=${question.questionNumber}) не зависимый, возвращаем ${options.length} опций`);
                return options;
            }
            
            const dependsOnQuestionId = question.dependencies[0].depends_on_question_id;
            console.log(`🔗 ФИЛЬТР: Вопрос ${question.id} (questionNumber=${question.questionNumber}) зависит от questionNumber=${dependsOnQuestionId}`);
            console.log(`   question.dependencies:`, JSON.stringify(question.dependencies));
            
            // 🎯 ПОЛУЧАЕМ АКТУАЛЬНОЕ ЗНАЧЕНИЕ ИЗ DOM ВМЕСТО currentAnswers
            const parentSelectElement = document.getElementById(`question_${dependsOnQuestionId}`);
            if (!parentSelectElement) {
                console.log(`❌ ФИЛЬТР: Не найден DOM элемент для родительского вопроса ${dependsOnQuestionId}`);
                console.log(`   Пробуем найти элемент в DOM:`, document.querySelector(`[name="question_${dependsOnQuestionId}"]`));
                return [];
            }
            
            let parentValue, parentGuid;
            
            // Проверяем, это input с datalist или обычный select
            const datalistId = parentSelectElement.getAttribute('list');
            
            console.log(`🔍 ДЕБАГ ФИЛЬТРА: Тип родительского элемента:`, {
                tagName: parentSelectElement.tagName,
                type: parentSelectElement.type,
                hasList: !!datalistId,
                datalistId: datalistId,
                currentValue: parentSelectElement.value
            });
            
            if (datalistId) {
                // Это input с datalist - получаем значение из input
                parentValue = parentSelectElement.value;
                
                console.log(`🔍 ДЕБАГ ФИЛЬТРА: INPUT с DATALIST - введенное значение: "${parentValue}"`);
                
                if (!parentValue) {
                    console.log(`🔗 ФИЛЬТР: Нет введенного значения в родительском вопросе ${dependsOnQuestionId}, возвращаем пустой список`);
                    return [];
                }
                
                // Пытаемся найти соответствующую option в datalist для получения data-original и guid
                const datalist = document.getElementById(datalistId);
                if (datalist) {
                    console.log(`🔍 ДЕБАГ ФИЛЬТРА: Datalist найден, всего options: ${datalist.options.length}`);
                    
                    // Показываем все опции в datalist для отладки
                    Array.from(datalist.options).forEach((opt, idx) => {
                        if (idx < 5) { // Показываем первые 5 для примера
                            console.log(`  option[${idx}]: value="${opt.value}", data-original="${opt.getAttribute('data-original')}", data-guid="${opt.getAttribute('data-guid')}"`);
                        }
                    });
                    
                    const matchingOption = Array.from(datalist.options).find(opt => opt.value === parentValue);
                    if (matchingOption) {
                        // Используем data-original (исходное значение без экранирования) для фильтрации
                        const originalParentValue = parentValue;
                        parentValue = matchingOption.getAttribute('data-original') || parentValue;
                        parentGuid = matchingOption.getAttribute('data-guid');
                        console.log(`✅ ДЕБАГ ФИЛЬТРА: Найдена соответствующая option в datalist!`);
                        console.log(`   - Введенное значение: "${originalParentValue}"`);
                        console.log(`   - data-original: "${parentValue}"`);
                        console.log(`   - data-guid: "${parentGuid}"`);
                        console.log(`   - Используем для фильтрации: "${parentValue}"`);
                    } else {
                        // Пользователь ввел кастомное значение, которого нет в datalist
                        console.warn(`⚠️ ДЕБАГ ФИЛЬТРА: Введено кастомное значение "${parentValue}", не найдено в datalist!`);
                        parentGuid = null;
                    }
                } else {
                    console.error(`❌ ДЕБАГ ФИЛЬТРА: Datalist с id="${datalistId}" не найден!`);
                }
            } else if (parentSelectElement.tagName === 'SELECT') {
                // Обычный select
                console.log(`🔍 ДЕБАГ ФИЛЬТРА: SELECT элемент`);
                const selectedOption = parentSelectElement.options[parentSelectElement.selectedIndex];
                
                console.log(`🔍 ДЕБАГ ФИЛЬТРА: Выбранная option:`, {
                    exists: !!selectedOption,
                    value: selectedOption?.value,
                    text: selectedOption?.text,
                    'data-original': selectedOption?.getAttribute('data-original'),
                    'data-guid': selectedOption?.getAttribute('data-guid')
                });
                
                if (!selectedOption || !selectedOption.value) {
                    console.log(`🔗 ФИЛЬТР: Нет выбранного значения в родительском вопросе ${dependsOnQuestionId}, возвращаем пустой список`);
                    return [];
                }
                
                // Получаем актуальные данные из DOM - приоритет data-original если есть
                const originalParentValue = selectedOption.value;
                parentValue = selectedOption.getAttribute('data-original') || selectedOption.value;
                parentGuid = selectedOption.getAttribute('data-guid');
                
                console.log(`✅ ДЕБАГ ФИЛЬТРА: SELECT значение получено:`);
                console.log(`   - selectedOption.value: "${originalParentValue}"`);
                console.log(`   - data-original: "${selectedOption.getAttribute('data-original')}"`);
                console.log(`   - Используем для фильтрации: "${parentValue}"`);
                console.log(`   - data-guid: "${parentGuid}"`);
            } else {
                // Обычный input - используем как есть
                console.log(`🔍 ДЕБАГ ФИЛЬТРА: Обычный INPUT элемент`);
                parentValue = parentSelectElement.value;
                if (!parentValue) {
                    console.log(`🔗 ФИЛЬТР: Нет введенного значения в родительском вопросе ${dependsOnQuestionId}, возвращаем пустой список`);
                    return [];
                }
                parentGuid = null;
            }
            
            console.log(`🔗 ФИЛЬТР: Актуальное значение из DOM для вопроса ${dependsOnQuestionId}:`);
            console.log(`  - value: "${parentValue}"`);
            console.log(`  - data-guid: "${parentGuid}"`);
            
            // Определяем фильтр: приоритет GUID, иначе value
            const useGuidFilter = parentGuid && parentGuid !== '' && parentGuid !== 'null';
            const filterValue = useGuidFilter ? parentGuid : parentValue;
            const filterType = useGuidFilter ? 'parent_guid' : 'parent_value';
            
            console.log(`🎯 КРИТИЧЕСКАЯ ТОЧКА: Применяем фильтр`);
            console.log(`   - Тип фильтра: "${filterType}"`);
            console.log(`   - Значение для фильтрации: "${filterValue}"`);
            console.log(`   - useGuidFilter: ${useGuidFilter}`);
            
            // � ТОЧКА ОСТАНОВКИ ДЛЯ ОТЛАДКИ
            debugger; // ОТКРОЙТЕ DevTools (F12) - выполнение остановится здесь!
            
            // �🚨 ДЕБАГ: ПРОВЕРЯЕМ ИСХОДНЫЕ ОПЦИИ ПЕРЕД ФИЛЬТРАЦИЕЙ
            console.log(`🚨 ДЕБАГ ФИЛЬТРА - ИСХОДНЫЕ ОПЦИИ для вопроса ${question.id} (всего ${options.length}):`);
            console.table(options.map(opt => ({
                value: opt.value,
                parent_guid: opt.parent_guid,
                parent_value: opt.parent_value
            })));
            
            // Фильтруем опции
            const filteredOptions = options.filter(option => {
                let matches = false;
                if (filterType === 'parent_guid') {
                    matches = option.parent_guid === filterValue;
                    console.log(`  🔍 Проверяем GUID: "${option.value}" - option.parent_guid="${option.parent_guid}" === filterValue="${filterValue}" ? ${matches}`);
                } else {
                    matches = option.parent_value === filterValue;
                    console.log(`  🔍 Проверяем VALUE: "${option.value}" - option.parent_value="${option.parent_value}" === filterValue="${filterValue}" ? ${matches}`);
                }
                
                if (matches) {
                    console.log(`  ✅ СООТВЕТСТВИЕ: "${option.value}"`);
                }
                
                return matches;
            });
            
            // 🚨 ДЕБАГ: ПРОВЕРЯЕМ РЕЗУЛЬТАТ ФИЛЬТРАЦИИ
            console.log(`🚨 ИТОГО ФИЛЬТРАЦИИ для вопроса ${question.id}:`);
            console.log(`   - Было опций: ${options.length}`);
            console.log(`   - Стало опций: ${filteredOptions.length}`);
            console.log(`   - Отфильтрованные опции:`, filteredOptions.map(opt => opt.value));
            
            return filteredOptions;
        }

        /**
         * Генерация отдельного вопроса в bundle режиме
         */
        function generateBundleQuestion(question, currentAnswers, preloadedOptions, stepNum) {
            // Отладка для первого шага и важных вопросов
            const debugQuestions = [151, 152, 153, 154, 156, 157]; // Первые вопросы и важные
            const shouldDebug = debugQuestions.includes(question.id) || stepNum === 1;
            
            if (shouldDebug) {
                console.log(`🎯 === ГЕНЕРАЦИЯ ВОПРОСА ${question.id} (${question.text}) ===`);
            }
            
            const questionId = `question_${question.questionNumber}`;
            
            // Ищем ответ по правильному ключу: step_{stepNum}_question_{question_questionNumber}
            const answerKey = `step_${stepNum}_question_${question.questionNumber}`;
            const currentAnswer = currentAnswers[answerKey] || {};
            const currentValue = currentAnswer.value || '';
            
            if (shouldDebug) {
                console.log(`📋 ПОИСК ТЕКУЩЕГО ОТВЕТА для ${question.text}:`);
                console.log(`  - answerKey: "${answerKey}"`);
                console.log(`  - currentAnswer:`, currentAnswer);
                console.log(`  - currentValue: "${currentValue}"`);
                console.log(`  - все доступные ключи в currentAnswers:`, Object.keys(currentAnswers));
            }
            
            const isRequired = question.required ? 'required' : '';
            const requiredMark = question.required ? '<span style="color: red;">*</span>' : '';
            
            let inputHtml = '';
            
            // Обработка разных типов полей
            switch (question.type) {
                case 'string':  // Исправляем text -> string
                    inputHtml = `
                        <input type="text" 
                               id="${questionId}" 
                               name="${questionId}" 
                               class="form-input" 
                               value="${currentValue}" 
                               ${isRequired}
                               placeholder="Введите ответ...">
                    `;
                    break;
                    
                case 'numeric':
                    inputHtml = `
                        <input type="number" 
                               id="${questionId}" 
                               name="${questionId}" 
                               class="form-input" 
                               value="${currentValue}" 
                               ${isRequired}
                               placeholder="Введите число...">
                    `;
                    break;
                    
                case 'date':
                    // Используем нативный HTML5 date picker с ISO форматом YYYY-MM-DD
                    // Преобразуем currentValue в ISO формат если нужно
                    let isoDate = '';
                    if (currentValue) {
                        // Если значение в формате dd.mm.yyyy, конвертируем в ISO
                        if (/^\d{2}\.\d{2}\.\d{4}$/.test(currentValue)) {
                            isoDate = parseDisplayDateToIso(currentValue);
                        } else if (/^\d{4}-\d{2}-\d{2}$/.test(currentValue)) {
                            // Уже в ISO формате
                            isoDate = currentValue;
                        } else {
                            // Попробуем преобразовать через Date
                            const d = new Date(currentValue);
                            if (!isNaN(d.getTime())) {
                                const yyyy = d.getFullYear();
                                const mm = String(d.getMonth() + 1).padStart(2, '0');
                                const dd = String(d.getDate()).padStart(2, '0');
                                isoDate = `${yyyy}-${mm}-${dd}`;
                            }
                        }
                    }
                    inputHtml = `
                        <input type="date" 
                               id="${questionId}" 
                               name="${questionId}" 
                               class="form-input date-input" 
                               value="${isoDate}" 
                               ${isRequired}>
                    `;
                    break;
                    
                case 'boolean':
                    // Если нет значения, устанавливаем по умолчанию false
                    const boolValue = currentValue !== undefined && currentValue !== null ? currentValue : 'false';
                    const isChecked = boolValue === 'true' || boolValue === true ? 'checked' : '';
                    inputHtml = `
                        <div style="margin-top: 8px;">
                            <label style="display: flex; align-items: center; cursor: pointer;">
                                <input type="checkbox" 
                                       id="${questionId}" 
                                       name="${questionId}" 
                                       class="form-checkbox" 
                                       value="true"
                                       ${isChecked}
                                       ${isRequired}
                                       style="margin-right: 8px;">
                                <span>Да</span>
                            </label>
                        </div>
                    `;
                    break;
                    
                case 'select':
                    // ПРИОРИТЕТ: сначала пробуем по source (более надежно)
                    const sourceOptionsKey = question.source;
                    let options = sourceOptionsKey ? (preloadedOptions[sourceOptionsKey] || []) : [];
                    
                    // Если не нашли по source, пробуем по questionNumber (fallback)
                    const questionOptionsKey = `question_${question.questionNumber}`;
                    if (options.length === 0 && questionOptionsKey) {
                        options = preloadedOptions[questionOptionsKey] || [];
                    }
                    
                    console.log(`🔍 BUNDLE SELECT: Вопрос "${question.text}"`);
                    console.log(`  - question.id: ${question.id}`);
                    console.log(`  - question.questionNumber: ${question.questionNumber}`);
                    console.log(`  - question.source: "${question.source}"`);
                    console.log(`  - question.source_type: "${question.source_type}"`);
                    console.log(`  - questionOptionsKey: "${questionOptionsKey}"`);
                    console.log(`  - sourceOptionsKey: "${sourceOptionsKey}"`);
                    console.log(`  - Найдено по questionOptionsKey: ${preloadedOptions[questionOptionsKey]?.length || 0} опций`);
                    console.log(`  - Найдено по sourceOptionsKey: ${preloadedOptions[sourceOptionsKey]?.length || 0} опций`);
                    console.log(`  - Итого используем ДО фильтрации: ${options.length} опций`);
                    
                    // 🔥 ПРИМЕНЯЕМ ФИЛЬТР ЗАВИСИМОСТЕЙ
                    options = applyDependencyFilter(question, options, currentAnswers, stepNum);
                    console.log(`  - После фильтра зависимостей: ${options.length} опций`);
                    
                    if (options.length === 0) {
                        console.error(`❌ BUNDLE SELECT: НЕ НАЙДЕНЫ ОПЦИИ для вопроса ${question.id}`);
                        console.log('🔍 BUNDLE: Все доступные ключи в preloaded_options:', Object.keys(preloadedOptions));
                        console.log('🔍 BUNDLE: Первые 10 значений:', Object.keys(preloadedOptions).slice(0, 10).map(k => `${k}: ${preloadedOptions[k]?.length || 0} items`));
                    }
                    
                    // ВАЖНО: Проверяем есть ли GUID в опциях
                    const hasGuid = options.some(opt => opt.guid && opt.guid !== 'undefined' && opt.guid.length > 10);
                    if (shouldDebug) {
                        console.log(`🔍 BUNDLE: GUID статус для вопроса ${question.id}: ${hasGuid ? 'есть' : 'отсутствует'}`);
                    }
                    
                    if (!hasGuid && options.length > 0 && shouldDebug) {
                        console.log(`⚠️ BUNDLE: GUID отсутствует в bundle для вопроса ${question.id}, может потребоваться загрузка с сервера`);
                        // TODO: Здесь можно добавить дозагрузку с сервера если нужно
                    }
                    
                    
                    let selectOptions = '<option value="">Выберите...</option>';
                    
                    // АВТОВЫБОР: Если есть только одно непустое значение - выбираем его автоматически
                    let autoSelectedValue = null;
                    let autoSelectedGuid = null;
                    if (options.length === 1 && options[0].value && options[0].value.trim().length >= 1 && !currentValue) {
                        autoSelectedValue = options[0].value;
                        autoSelectedGuid = options[0].guid || '';
                        console.log(`✨ АВТОВЫБОР для вопроса ${question.id}: единственное значение "${autoSelectedValue}"`);
                    }
                    
                    options.forEach((option, index) => {
                        if (shouldDebug) {
                            console.log(`🔍 BUNDLE OPTION ${index + 1} DEBUG:`, option);
                            console.log(`🔍 BUNDLE OPTION ${index + 1} KEYS:`, Object.keys(option));
                            console.log(`🔍 BUNDLE OPTION ${index + 1} GUID CHECK:`);
                            console.log(`  - option.guid: "${option.guid}"`);
                            console.log(`  - option.id: "${option.id}"`);
                            console.log(`  - typeof option.guid: ${typeof option.guid}`);
                            console.log(`  - option.hasOwnProperty('guid'): ${option.hasOwnProperty('guid')}`);
                        }
                        
                        // ПОСЛЕ ИСПРАВЛЕНИЯ РАСПАКОВКИ: теперь поля правильно распределены
                        // option.value содержит человекочитаемое название
                        // option.guid содержит правильный GUID
                        let fullValue = option.value;
                        
                        if (shouldDebug) {
                            console.log(`  - Исходный value: "${option.value}"`);
                            console.log(`  - Предварительный fullValue: "${fullValue}"`);
                        }
                        
                        // Обрабатываем французские кавычки - заменяем на обычные
                        if (fullValue && typeof fullValue === 'string') {
                            const oldValue = fullValue;
                            fullValue = fullValue.replace(/«/g, '"').replace(/»/g, '"');
                            if (oldValue !== fullValue) {
                                console.log(`  - Заменили кавычки: "${oldValue}" -> "${fullValue}"`);
                            }
                        }
                        
                        // УБИРАЕМ УСТАРЕВШУЮ ЛОГИКУ - больше не нужно проверять обрезку,
                        // так как поля теперь правильно распределены в распаковке bundle
                        
                        const optionValue = fullValue;
                        const optionDisplay = fullValue;
                        const optionGuid = option.guid || '';
                        
                        // СТРОГОЕ СРАВНЕНИЕ: 
                        // 1. Приоритет: сравнение по GUID (если оба заполнены)
                        // 2. Если GUID нет или не совпадает - сравнение по точному значению
                        // 3. Автовыбор единственного значения
                        let isSelected = false;
                        
                        if (currentAnswer.guid && optionGuid && currentAnswer.guid === optionGuid) {
                            // Совпадение по GUID (самый надежный способ)
                            isSelected = true;
                            if (shouldDebug) console.log(`  ✅ ВЫБРАН ПО GUID: "${currentAnswer.guid}" === "${optionGuid}"`);
                        } else if (currentValue && currentValue === optionValue) {
                            // Точное совпадение по значению
                            isSelected = true;
                            if (shouldDebug) console.log(`  ✅ ВЫБРАН ПО ТОЧНОМУ ЗНАЧЕНИЮ: "${currentValue}" === "${optionValue}"`);
                        } else if (autoSelectedValue && optionValue === autoSelectedValue) {
                            // Автовыбор единственного доступного значения
                            isSelected = true;
                            if (shouldDebug) console.log(`  ✨ АВТОВЫБРАН: единственное значение "${optionValue}"`);
                        } else {
                            if (shouldDebug) console.log(`  ❌ НЕ ВЫБРАН: currentValue="${currentValue}", optionValue="${optionValue}", currentGuid="${currentAnswer.guid}", optionGuid="${optionGuid}"`);
                        }
                        
                        const selectedAttr = isSelected ? 'selected' : '';
                        
                        if (shouldDebug) {
                            console.log(`  - Финальный optionValue: "${optionValue}"`);
                            console.log(`  - Финальный optionDisplay: "${optionDisplay}"`);
                            console.log(`  - optionGuid: "${optionGuid}"`);
                        }
                        
                        selectOptions += `<option value="${optionValue}" data-guid="${optionGuid}" ${selectedAttr}>${optionDisplay}</option>`;
                        
                        if (shouldDebug) {
                            console.log(`  - Созданный HTML: <option value="${optionValue}" data-guid="${optionGuid}" ${selectedAttr}>${optionDisplay}</option>`);
                        }
                    });
                    
                    // HTML5 datalist для автодополнения с возможностью кастомного ввода
                    const datalistId = `datalist_${questionId}`;
                    
                    // Генерируем datalist с правильным HTML-экранированием
                    const datalist = document.createElement('datalist');
                    datalist.id = datalistId;
                    
                    options.forEach((option) => {
                        const optionValue = option.value;
                        const optionGuid = option.guid || '';
                        
                        // Создаем option через DOM API (JavaScript автоматически экранирует)
                        const opt = document.createElement('option');
                        opt.value = optionValue;  // JavaScript сам экранирует
                        opt.setAttribute('data-guid', optionGuid);
                        opt.setAttribute('data-original', optionValue);
                        datalist.appendChild(opt);
                    });
                    
                    // Используем DOM API для безопасного экранирования
                    inputHtml = `
                        <input type="text" 
                               id="${questionId}" 
                               name="${questionId}" 
                               class="form-input" 
                               list="${datalistId}"
                               value="${escapeHtml(currentValue)}"
                               ${isRequired}
                               placeholder="Выберите или введите значение..."
                               onchange="handleBundleInputChange(this, ${question.questionNumber})"
                               oninput="handleBundleInputChange(this, ${question.questionNumber})"
                               autocomplete="off">
                        ${datalist.outerHTML}
                    `;
                    break;
                
                case 'multiselect':
                    // Multiselect с чекбоксами для выбора нескольких вариантов
                    // Сохраняет ответы через запятую: "Ноутбук, Монитор, Клавиатура"
                    const multiquestionOptionsKey = `question_${question.questionNumber}`;
                    let multioptions = preloadedOptions[multiquestionOptionsKey] || [];
                    
                    // Fallback на source если нет по question number
                    if (multioptions.length === 0 && question.source) {
                        multioptions = preloadedOptions[question.source] || [];
                    }
                    
                    console.log(`🔍 MULTISELECT: Вопрос "${question.text}", найдено ${multioptions.length} опций`);
                    
                    // Парсим текущее значение (разделённое запятыми)
                    const selectedValues = currentValue ? currentValue.split(',').map(v => v.trim()) : [];
                    console.log(`🔍 MULTISELECT: Текущие выбранные значения:`, selectedValues);
                    
                    let checkboxesHtml = '<div style="margin-top: 8px;">';
                    
                    multioptions.forEach((option, index) => {
                        const optionValue = option.value || '';
                        const optionGuid = option.guid || '';
                        const checkboxId = `${questionId}_${index}`;
                        
                        // Проверяем выбран ли этот вариант
                        const isChecked = selectedValues.includes(optionValue) ? 'checked' : '';
                        
                        checkboxesHtml += `
                            <label style="display: flex; align-items: center; margin-bottom: 8px; cursor: pointer;">
                                <input type="checkbox" 
                                       id="${checkboxId}" 
                                       name="${questionId}" 
                                       class="form-checkbox multiselect-checkbox" 
                                       value="${optionValue}"
                                       data-guid="${optionGuid}"
                                       data-question-id="${questionId}"
                                       ${isChecked}
                                       onchange="handleMultiselectChange(this, ${question.questionNumber})"
                                       style="margin-right: 8px;">
                                <span>${optionValue}</span>
                            </label>
                        `;
                    });
                    
                    checkboxesHtml += '</div>';
                    
                    // Скрытое поле для хранения итогового значения (через запятую)
                    checkboxesHtml += `
                        <input type="hidden" 
                               id="${questionId}_value" 
                               name="${questionId}_value" 
                               value="${currentValue}">
                    `;
                    
                    inputHtml = checkboxesHtml;
                    break;
                    
                case 'textarea':
                    inputHtml = `
                        <textarea id="${questionId}" 
                                  name="${questionId}" 
                                  class="form-input" 
                                  rows="4" 
                                  ${isRequired}
                                  placeholder="Введите ответ...">${currentValue}</textarea>
                    `;
                    break;
                    
                default:
                    // Fallback для неизвестных типов
                    inputHtml = `
                        <input type="text" 
                               id="${questionId}" 
                               name="${questionId}" 
                               class="form-input" 
                               value="${currentValue}" 
                               ${isRequired}
                               placeholder="Введите ответ...">
                    `;
                    break;
            }
            
            return `
                <div class="form-group" style="margin-bottom: 16px;">
                    <label for="${questionId}" class="form-label" style="display: block; margin-bottom: 4px; font-weight: 500; color: #333;">
                        ${question.text} ${requiredMark}
                    </label>
                    ${inputHtml}
                </div>
            `;
        }

        /**
         * Генерация селектора шагов для bundle режима с новой системой доступности
         */
        function generateBundleStepSelector(bundle) {
            let options = '';
            
            // Используем новую систему: показываем от 1 до максимально просмотренного
            const totalSteps = bundle.steps.length;
            const accessibleSteps = getAccessibleSteps(totalSteps);
            
            console.log(`🔧 НОВАЯ ЛОГИКА generateBundleStepSelector: доступные шаги=[${accessibleSteps.join(', ')}]`);
            
            accessibleSteps.forEach(stepNum => {
                const step = bundle.steps[stepNum - 1]; // массив с индекса 0
                if (step) {
                    options += `<option value="${stepNum}">${stepNum}. ${step.title}</option>`;
                }
            });
            
            return options;
        }

        /**
         * Настройка навигации в bundle режиме
         */
        function setupBundleNavigation(bundle) {
            window.bundleData = bundle;
            
            // Устанавливаем стартовый шаг: используем getMaxViewedStep() который уже учитывает приоритеты
            const maxViewedStep = getMaxViewedStep();
            window.currentBundleStep = Math.max(1, maxViewedStep);
            
            console.log(`🎯 Стартовый шаг установлен: ${window.currentBundleStep} (maxViewed с бэкенда: ${maxViewedStep})`);
            
            // Переопределяем функции навигации для bundle режима
            window.originalNextStep = nextStep;
            window.originalPreviousStep = previousStep;
            window.originalGoToStep = goToStep;
            
            // Новые мгновенные функции навигации
            window.nextStep = bundleNextStep;
            window.previousStep = bundlePreviousStep;
            window.goToStep = bundleGoToStep;
            
            // Обновляем селектор шагов с учетом максимального просмотренного
            setTimeout(() => {
                updateStepSelector();
                console.log(`🔧 Селектор шагов обновлен для стартового шага ${window.currentBundleStep}`);
            }, 100);
        }

        /**
         * Показать конкретный шаг в bundle режиме (мгновенно)
         */
        function showBundleStep(stepNumber) {
            const bundle = window.bundleData;
            if (!bundle || stepNumber < 1 || stepNumber > bundle.steps.length) return;
            
            // Обновляем max_viewed_step только если перешли НА СЛЕДУЮЩИЙ шаг (не назад!)
            const currentMax = getMaxViewedStep();
            if (stepNumber > currentMax) {
                setLastEditedStep(stepNumber);
            }
            
            // Скрываем все шаги
            for (let i = 1; i <= bundle.steps.length; i++) {
                const stepElement = document.getElementById(`step_${i}`);
                if (stepElement) {
                    stepElement.style.display = 'none';
                }
            }
            
            // Показываем нужный шаг
            const targetStep = document.getElementById(`step_${stepNumber}`);
            if (targetStep) {
                targetStep.style.display = 'block';
            }
            
            // Обновляем UI
            const stepSelector = document.getElementById('stepSelector');
            if (stepSelector) {
                stepSelector.value = stepNumber;
            }
            
            const currentStepNumberElement = document.getElementById('currentStepNumber');
            if (currentStepNumberElement) {
                currentStepNumberElement.textContent = stepNumber;
            }
            
            // Обновляем кнопки навигации
            const prevBtn = document.getElementById('prevBtn');
            const nextBtn = document.getElementById('nextBtn');
            
            if (prevBtn) {
                prevBtn.disabled = stepNumber === 1;
            }
            
            if (nextBtn) {
                // Используем новую централизованную проверку доступности следующего шага
                const totalSteps = bundle.steps.length;
                const canGoNext = canGoToNextStep(stepNumber, totalSteps);
                
                nextBtn.disabled = !canGoNext;
                
                console.log(`🔧 НОВАЯ ЛОГИКА: Кнопка "Далее" отключена: ${nextBtn.disabled}`);
            }
            
            window.currentBundleStep = stepNumber;
            
            console.log(`⚡ BUNDLE: Мгновенный переход к шагу ${stepNumber}`);
            
            // 🎯 ФИЛЬТРАЦИЯ ЗАВИСИМЫХ ПОЛЕЙ ПРИ ПЕРЕХОДЕ К ШАГУ
            setTimeout(() => {
                applyStepDependencyFilters(stepNumber);
            }, 50);
        }


        
        /**
         * Получить номер шага по ID вопроса
         */
        function getStepNumberByQuestionId(questionId) {
            if (!window.bundleData) return null;
            
            for (const step of window.bundleData.steps) {
                for (const question of step.content) {
                    // Поддерживаем поиск и по ID и по questionNumber для совместимости
                    if (question.id == questionId || question.questionNumber == questionId) {
                        return step.step_num;
                    }
                }
            }
            return null;
        }
        
        /**
         * Найти следующий доступный шаг (с учетом пропусков)
         */
        function findNextAvailableStep(currentStep) {
            if (!window.bundleData) return currentStep + 1;
            
            let nextStep = currentStep + 1;
            const totalSteps = window.bundleData.steps.length;
            
            while (nextStep <= totalSteps) {
                const stepData = window.bundleData.steps.find(step => step.step_num === nextStep);
                
                if (!stepData) {
                    break; // Шаг не найден
                }
                
                if (!shouldSkipStep(nextStep)) {  // Используем новую функцию
                    return nextStep; // Нашли доступный шаг
                }
                
                console.log(`⏭️ Пропускаем шаг ${nextStep} по условиям skip_conditions`);
                nextStep++;
            }
            
            return nextStep; // Возвращаем последний + 1 если все пропущены
        }

        /**
         * Найти предыдущий доступный шаг (с учетом пропуска)
         */
        function findPreviousAvailableStep(currentStep) {
            if (!window.bundleData) return currentStep - 1;
            
            let prevStep = currentStep - 1;
            
            while (prevStep >= 1) {
                const stepData = window.bundleData.steps.find(step => step.step_num === prevStep);
                
                if (!stepData) {
                    break; // Шаг не найден
                }
                
                if (!shouldSkipStep(prevStep)) {  // Используем функцию проверки пропуска
                    return prevStep; // Нашли доступный шаг
                }
                
                console.log(`⏮️ Пропускаем шаг ${prevStep} при движении назад по условиям skip_conditions`);
                prevStep--;
            }
            
            return prevStep; // Возвращаем 0 или меньше если все пропущены
        }

        /**
         * Валидация обязательных полей для текущего шага
         */
        function validateRequiredFields() {
            if (!window.bundleData) {
                return true; // Если нет данных, пропускаем валидацию
            }
            
            const currentStep = window.currentBundleStep;
            const stepData = window.bundleData.steps.find(step => step.step_num === currentStep);
            
            if (!stepData || !stepData.questions) {
                return true;
            }
            
            const requiredFields = stepData.questions.filter(question => question.required);
            const missingFields = [];
            
            for (const question of requiredFields) {
                const questionId = `question_${question.questionNumber}`;
                const element = document.getElementById(questionId);
                
                if (!element) {
                    continue;
                }
                
                let isEmpty = false;
                
                if (element.type === 'checkbox') {
                    // Для boolean полей (checkbox) любое состояние валидно (true/false)
                    // Проверяем только что пользователь взаимодействовал с элементом
                    // В данном случае считаем что checkbox всегда имеет значение (checked или unchecked)
                    isEmpty = false; // Boolean поле никогда не считается пустым
                } else if (element.tagName === 'SELECT') {
                    // Для select проверяем что выбрано значение
                    isEmpty = !element.value || element.value.trim() === '';
                } else {
                    // Для остальных полей проверяем что есть значение
                    isEmpty = !element.value || element.value.trim() === '';
                }
                
                if (isEmpty) {
                    missingFields.push(question.text);
                }
            }
            
            if (missingFields.length > 0) {
                alert('Вопросы отмеченные звездочкой обязательны к заполнению');
                return false;
            }
            
            return true;
        }

        /**
         * Bundle версия nextStep - мгновенная навигация с новой системой доступности
         */
        function bundleNextStep() {
            if (!window.bundleData) {
                console.error('❌ bundleData не инициализирован');
                return;
            }
            
            // Валидация обязательных полей перед переходом
            if (!validateRequiredFields()) {
                return; // Прерываем переход если есть незаполненные обязательные поля
            }
            
            const currentStep = window.currentBundleStep;
            const totalSteps = window.bundleData.steps.length;
            
            // Находим следующий доступный шаг с учетом условий пропуска
            const nextStep = findNextAvailableStep(currentStep);
            
            // ПРОВЕРКА: есть ли следующий шаг
            if (nextStep <= totalSteps) {
                // Обновляем максимально просмотренный шаг
                setMaxViewedStep(nextStep);
                
                showBundleStep(nextStep);
                
                // Обновляем селектор шагов
                updateStepSelector();
            } else {
                console.log('📍 BUNDLE: Достигнут последний шаг');
            }
        }

        /**
         * Bundle версия previousStep - мгновенная навигация с учетом пропуска шагов
         */
        function bundlePreviousStep() {
            if (!window.bundleData) {
                console.error('❌ bundleData не инициализирован');
                return;
            }
            
            const currentStep = window.currentBundleStep;
            
            // Находим предыдущий доступный шаг с учетом условий пропуска
            const prevStep = findPreviousAvailableStep(currentStep);
            
            // ПРОВЕРКА: есть ли предыдущий шаг
            if (prevStep >= 1) {
                showBundleStep(prevStep);
                
                // Обновляем селектор шагов
                updateStepSelector();
            } else {
                console.log('📍 BUNDLE: Достигнут первый шаг');
            }
        }

        /**
         * Bundle версия goToStep с проверкой доступности
         */
        function bundleGoToStep(stepNumber) {
            if (!window.bundleData) {
                console.error('❌ bundleData не инициализирован');
                return;
            }
            
            const step = parseInt(stepNumber);
            const totalSteps = window.bundleData.steps.length;
            
            // Используем новую централизованную проверку доступности
            if (isStepAccessible(step, totalSteps)) {
                // Обновляем максимально просмотренный шаг если переходим дальше
                setMaxViewedStep(step);
                
                showBundleStep(step);
            } else {
                console.log(`❌ Шаг ${step} недоступен для навигации`);
            }
        }

        /**
         * Обновить селектор шагов после изменения ответов
         */
        function updateStepSelector() {
            const stepSelector = document.getElementById('stepSelector');
            if (stepSelector && window.bundleData) {
                const currentValue = stepSelector.value;
                stepSelector.innerHTML = generateBundleStepSelector(window.bundleData);
                
                console.log(`🔧 Обновили селектор шагов, доступные: ${getAccessibleSteps(window.bundleData.steps.length)}`);
                
                // Восстанавливаем выбранное значение если оно доступно
                if (stepSelector.querySelector(`option[value="${currentValue}"]`)) {
                    stepSelector.value = currentValue;
                } else {
                    // Если текущее значение недоступно, устанавливаем текущий шаг
                    stepSelector.value = window.currentBundleStep;
                }
            }
        }

        /**
         * Обработка изменения select поля в bundle режиме
         */
        function handleBundleSelectChange(selectElement, questionId) {
            console.log('🔄 BUNDLE SELECT CHANGE EVENT:');
            console.log(`  - questionId: ${questionId}`);
            console.log(`  - selectElement.value: "${selectElement.value}"`);
            
            const selectedOption = selectElement.options[selectElement.selectedIndex];
            console.log(`  - selectedOption.value: "${selectedOption.value}"`);
            console.log(`  - selectedOption.text: "${selectedOption.text}"`);
            console.log(`  - data-guid: "${selectedOption.getAttribute('data-guid')}"`);
            
            // ПРИОРИТЕТ: Если есть GUID - используем его для фильтрации по parent_guid, иначе по parent_value
            const selectedGuid = selectedOption.getAttribute('data-guid');
            const useGuidFilter = selectedGuid && selectedGuid !== '' && selectedGuid !== 'null';
            
            const fullFilterValue = useGuidFilter ? selectedGuid : selectedOption.text;
            const filterType = useGuidFilter ? 'parent_guid' : 'parent_value';
            
            console.log(`🔄 Родительское поле question_${questionId} изменилось:`);
            console.log(`  - Фильтр по: ${filterType}`);
            console.log(`  - Значение фильтра: "${fullFilterValue}"`);
            
            // Ищем зависимые поля и обновляем их через новую логику
            const data = window.currentQuestionnaireData;
            
            // 💾 СОХРАНЯЕМ ОТВЕТ текущего поля
            if (data && data.current_answers) {
                const answerKey = `step_${data.current_step}_question_${questionId}`;
                const answerData = {
                    value: selectedOption.text,
                    guid: selectedGuid || null
                };
                data.current_answers[answerKey] = answerData;
                console.log(`💾 Сохранен ответ: ${answerKey} =`, answerData);
            }
            if (!data || !data.bundle || !data.bundle.steps) {
                console.log(`❌ Нет данных bundle.steps!`);
                return;
            }
            
            // Находим зависимые вопросы и перерендериваем их целиком
            const dependentQuestions = [];
            data.bundle.steps.forEach(step => {
                if (!step.questions) return;
                
                step.questions.forEach((question) => {
                    // Проверяем зависит ли вопрос от текущего (новый формат dependencies)
                    const hasDependencies = question.dependencies && question.dependencies.length > 0;
                    const dependsOnCurrentQuestion = hasDependencies && question.dependencies[0].depends_on_question_id == questionId;
                    
                    if (dependsOnCurrentQuestion) {
                        dependentQuestions.push(question);
                    }
                });
            });
            
            console.log(`🔍 Найдено ${dependentQuestions.length} зависимых вопросов от question_${questionId}`);
            
            // Обрабатываем каждый зависимый вопрос - ПЕРЕРЕНДЕРИВАЕМ ЦЕЛИКОМ
            dependentQuestions.forEach((question) => {
                const dependentFieldId = `question_${question.questionNumber}`;
                const dependentField = document.getElementById(dependentFieldId);
                
                console.log(`🔗 Перерендериваем зависимое поле: ${dependentFieldId}`);
                
                // 🧹 ОЧИЩАЕМ СОХРАНЕННЫЙ ОТВЕТ для зависимого поля
                const answerKey = `step_${data.current_step}_question_${question.questionNumber}`;
                if (data.current_answers && data.current_answers[answerKey]) {
                    console.log(`🧹 Очищаем сохраненный ответ: ${answerKey}`);
                    delete data.current_answers[answerKey];
                }
                
                if (dependentField && dependentField.tagName === 'SELECT') {
                    const bundle = window.currentQuestionnaireData.bundle;
                    const currentAnswers = window.currentQuestionnaireData.current_answers;
                    const currentStep = window.currentQuestionnaireData.current_step;
                    
                    // Получаем опции из bundle
                    const questionOptionsKey = `question_${question.questionNumber}`;
                    const sourceOptionsKey = question.source;
                    let options = bundle.preloaded_options[questionOptionsKey] || [];
                    if (options.length === 0 && sourceOptionsKey) {
                        options = bundle.preloaded_options[sourceOptionsKey] || [];
                    }
                    
                    console.log(`🔗 Исходные опции для ${dependentFieldId}: ${options.length}`);
                    
                    // 🎯 ПРИМЕНЯЕМ ЦЕНТРАЛИЗОВАННУЮ ФИЛЬТРАЦИЮ
                    const filteredOptions = applyDependencyFilter(question, options, currentAnswers, currentStep);
                    
                    console.log(`🔗 После фильтрации для ${dependentFieldId}: ${filteredOptions.length} опций`);
                    
                    // Перестраиваем опции select'a
                    dependentField.innerHTML = '<option value="">Выберите...</option>';
                    
                    filteredOptions.forEach(option => {
                        const fullValue = option.value;
                        const optionGuid = option.guid || '';
                        
                        // После очистки зависимых ответов - никто не выбран
                        dependentField.innerHTML += `<option value="${fullValue}" data-guid="${optionGuid}">${fullValue}</option>`;
                    });
                } else {
                    console.warn(`⚠️ Зависимое поле ${dependentFieldId} не найдено или не является SELECT`);
                }
            });
            
            // === СИСТЕМА ПРОПУСКА: сохраняем ответ и пересчитываем доступные шаги ===
            if (window.bundleCurrentAnswers) {
                window.bundleCurrentAnswers[questionId] = selectedOption.text;
                console.log(`🎯 [SKIP] Сохранен ответ: вопрос ${questionId} = "${selectedOption.text}"`);
                
                // Пересчитываем селектор шагов с учетом новых условий пропуска
                updateStepSelector();
            }
        }

        /**
         * Обработчик изменения multiselect (чекбоксы)
         * Собирает выбранные значения в строку через запятую
         */
        function handleMultiselectChange(checkboxElement, questionId) {
            console.log('🔄 MULTISELECT CHANGE EVENT:');
            console.log(`  - questionId: ${questionId}`);
            console.log(`  - checkbox value: "${checkboxElement.value}"`);
            console.log(`  - checkbox checked: ${checkboxElement.checked}`);
            
            const questionDomId = checkboxElement.getAttribute('data-question-id');
            
            // Находим все чекбоксы для этого вопроса
            const checkboxes = document.querySelectorAll(`input[data-question-id="${questionDomId}"].multiselect-checkbox`);
            
            // Собираем выбранные значения
            const selectedValues = [];
            checkboxes.forEach(cb => {
                if (cb.checked) {
                    selectedValues.push(cb.value);
                }
            });
            
            // Формируем строку через запятую
            const resultValue = selectedValues.join(', ');
            
            console.log(`  ✅ Выбранные значения: [${selectedValues.join(', ')}]`);
            console.log(`  ✅ Итоговая строка: "${resultValue}"`);
            
            // Сохраняем в скрытое поле
            const hiddenInput = document.getElementById(`${questionDomId}_value`);
            if (hiddenInput) {
                hiddenInput.value = resultValue;
            }
            
            // Помечаем поле как измененное для автосохранения
            if (checkboxElement.form) {
                checkboxElement.form.setAttribute('data-modified', 'true');
            }
        }

        /**
         * Обработчик изменения input-полей с datalist (для кастомного ввода в select)
         */
        function handleBundleInputChange(inputElement, questionId) {
            console.log('🔄 BUNDLE INPUT CHANGE EVENT (datalist):');
            console.log(`  - questionId: ${questionId}`);
            console.log(`  - inputElement.value: "${inputElement.value}"`);
            
            const inputValue = inputElement.value.trim();
            
            // Ищем соответствующую опцию в datalist для получения GUID и исходного значения
            const datalistId = inputElement.getAttribute('list');
            const datalist = document.getElementById(datalistId);
            let selectedGuid = null;
            let originalValue = inputValue;
            
            if (datalist) {
                const options = datalist.querySelectorAll('option');
                for (const option of options) {
                    // Сравниваем value из атрибута (с замененными кавычками)
                    if (option.value === inputValue) {
                        selectedGuid = option.getAttribute('data-guid');
                        // Берем исходное значение из data-original атрибута (там оригинальные кавычки)
                        originalValue = option.getAttribute('data-original') || inputValue;
                        console.log(`  ✅ Найдена опция в datalist: guid="${selectedGuid}", original="${originalValue}"`);
                        break;
                    }
                }
                
                if (!selectedGuid) {
                    console.log(`  ℹ️ Введено кастомное значение (не из списка)`);
                    // Для кастомного ввода: заменяем ' обратно на " (пользователь мог скопировать из списка)
                    originalValue = inputValue.replace(/'/g, '"');
                }
            }
            
            // ПРИОРИТЕТ: Если есть GUID - используем его для фильтрации, иначе по значению
            const useGuidFilter = selectedGuid && selectedGuid !== '' && selectedGuid !== 'null';
            const fullFilterValue = useGuidFilter ? selectedGuid : originalValue;
            const filterType = useGuidFilter ? 'parent_guid' : 'parent_value';
            
            console.log(`🔄 Родительское поле question_${questionId} изменилось:`);
            console.log(`  - Фильтр по: ${filterType}`);
            console.log(`  - Значение фильтра: "${fullFilterValue}"`);
            
            // Ищем зависимые поля и обновляем их
            const data = window.currentQuestionnaireData;
            
            // 💾 СОХРАНЯЕМ ОТВЕТ текущего поля
            if (data && data.current_answers) {
                const answerKey = `step_${data.current_step}_question_${questionId}`;
                const answerData = {
                    value: originalValue, // Используем исходное значение с правильными кавычками
                    guid: selectedGuid || null
                };
                data.current_answers[answerKey] = answerData;
                console.log(`💾 Сохранен ответ: ${answerKey} =`, answerData);
            }
            
            if (!data || !data.bundle || !data.bundle.steps) {
                console.log(`❌ Нет данных bundle.steps!`);
                return;
            }
            
            // Находим зависимые вопросы и перерендериваем их
            const dependentQuestions = [];
            data.bundle.steps.forEach(step => {
                if (!step.questions) return;
                
                step.questions.forEach((question) => {
                    const hasDependencies = question.dependencies && question.dependencies.length > 0;
                    const dependsOnCurrentQuestion = hasDependencies && question.dependencies[0].depends_on_question_id == questionId;
                    
                    if (dependsOnCurrentQuestion) {
                        dependentQuestions.push(question);
                    }
                });
            });
            
            console.log(`🔍 Найдено ${dependentQuestions.length} зависимых вопросов от question_${questionId}`);
            
            // Обрабатываем каждый зависимый вопрос
            dependentQuestions.forEach((question) => {
                const dependentFieldId = `question_${question.questionNumber}`;
                const dependentField = document.getElementById(dependentFieldId);
                
                console.log(`🔗 Обновляем зависимое поле: ${dependentFieldId}`);
                
                // 🧹 ОЧИЩАЕМ СОХРАНЕННЫЙ ОТВЕТ для зависимого поля
                const answerKey = `step_${data.current_step}_question_${question.questionNumber}`;
                if (data.current_answers && data.current_answers[answerKey]) {
                    console.log(`🧹 Очищаем сохраненный ответ: ${answerKey}`);
                    delete data.current_answers[answerKey];
                }
                
                if (dependentField) {
                    const bundle = window.currentQuestionnaireData.bundle;
                    const currentAnswers = window.currentQuestionnaireData.current_answers;
                    const currentStep = window.currentQuestionnaireData.current_step;
                    
                    // Получаем опции из bundle
                    const questionOptionsKey = `question_${question.questionNumber}`;
                    const sourceOptionsKey = question.source;
                    let options = bundle.preloaded_options[questionOptionsKey] || [];
                    if (options.length === 0 && sourceOptionsKey) {
                        options = bundle.preloaded_options[sourceOptionsKey] || [];
                    }
                    
                    console.log(`🔗 Исходные опции для ${dependentFieldId}: ${options.length}`);
                    
                    // 🎯 ПРИМЕНЯЕМ ЦЕНТРАЛИЗОВАННУЮ ФИЛЬТРАЦИЮ
                    const filteredOptions = applyDependencyFilter(question, options, currentAnswers, currentStep);
                    
                    console.log(`🔗 После фильтрации для ${dependentFieldId}: ${filteredOptions.length} опций`);
                    
                    // Проверяем тип зависимого поля (input с datalist или обычный select)
                    const datalistId = dependentField.getAttribute('list');
                    if (datalistId) {
                        // Обновляем datalist используя DOM API (безопасное экранирование)
                        const datalist = document.getElementById(datalistId);
                        if (datalist) {
                            datalist.innerHTML = '';
                            filteredOptions.forEach(option => {
                                const opt = document.createElement('option');
                                opt.value = option.value;  // JavaScript автоматически экранирует
                                opt.setAttribute('data-guid', option.guid || '');
                                opt.setAttribute('data-original', option.value);
                                datalist.appendChild(opt);
                            });
                            dependentField.value = '';
                            
                            // ✨ АВТОВЫБОР для datalist: Если только 1 опция - подставляем её автоматически
                            if (filteredOptions.length === 1 && filteredOptions[0].value && filteredOptions[0].value.trim().length >= 1) {
                                const singleOption = filteredOptions[0];
                                dependentField.value = singleOption.value;
                                console.log(`✨ АВТОВЫБОР зависимого datalist ${dependentFieldId}: единственное значение "${singleOption.value}"`);
                                
                                // Сохраняем автовыбранное значение
                                const answerKey = `step_${data.current_step}_question_${question.questionNumber}`;
                                data.current_answers[answerKey] = {
                                    value: singleOption.value,
                                    guid: singleOption.guid || null
                                };
                                console.log(`💾 Автосохранен ответ: ${answerKey} =`, data.current_answers[answerKey]);
                            }
                        }
                    } else if (dependentField.tagName === 'SELECT') {
                        // Обычный select - используем DOM API
                        dependentField.innerHTML = '';
                        const emptyOpt = document.createElement('option');
                        emptyOpt.value = '';
                        emptyOpt.textContent = 'Выберите...';
                        dependentField.appendChild(emptyOpt);
                        
                        filteredOptions.forEach(option => {
                            const opt = document.createElement('option');
                            opt.value = option.value;  // JavaScript автоматически экранирует
                            opt.textContent = option.value;  // Безопасно
                            opt.setAttribute('data-guid', option.guid || '');
                            dependentField.appendChild(opt);
                        });
                        
                        // ✨ АВТОВЫБОР: Если после фильтрации осталась только 1 опция - выбираем её автоматически
                        if (filteredOptions.length === 1 && filteredOptions[0].value && filteredOptions[0].value.trim().length >= 1) {
                            const singleOption = filteredOptions[0];
                            dependentField.value = singleOption.value;
                            console.log(`✨ АВТОВЫБОР зависимого поля ${dependentFieldId}: единственное значение "${singleOption.value}"`);
                            
                            // Сохраняем автовыбранное значение в current_answers
                            const answerKey = `step_${data.current_step}_question_${question.questionNumber}`;
                            data.current_answers[answerKey] = {
                                value: singleOption.value,
                                guid: singleOption.guid || null
                            };
                            console.log(`💾 Автосохранен ответ: ${answerKey} =`, data.current_answers[answerKey]);
                        }
                    }
                } else {
                    console.warn(`⚠️ Зависимое поле ${dependentFieldId} не найдено`);
                }
            });
            
            // === СИСТЕМА ПРОПУСКА: сохраняем ответ и пересчитываем доступные шаги ===
            if (window.bundleCurrentAnswers) {
                window.bundleCurrentAnswers[questionId] = originalValue; // Используем исходное значение
                console.log(`🎯 [SKIP] Сохранен ответ: вопрос ${questionId} = "${originalValue}"`);
                
                // Пересчитываем селектор шагов с учетом новых условий пропуска
                updateStepSelector();
            }
        }

        // updateDependentBundleField удалена - теперь используем handleBundleSelectChange