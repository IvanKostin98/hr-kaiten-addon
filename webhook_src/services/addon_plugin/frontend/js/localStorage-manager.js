/**
 * Менеджер локального хранения данных анкеты
 * Оптимизация производительности через кэширование в браузере
 */
class QuestionnaireLocalStorage {
    constructor(journalId, kaitenUserId) {
        this.journalId = journalId;
        this.kaitenUserId = kaitenUserId;
        this.storageKey = `questionnaire_${journalId}_${kaitenUserId}`;
        this.answersKey = `${this.storageKey}_answers`;
        this.metaKey = `${this.storageKey}_meta`;
    }

    /**
     * Сохранить полные данные анкеты в локальное хранилище
     */
    saveQuestionnaireData(data) {
        try {
            localStorage.setItem(this.storageKey, JSON.stringify({
                questionnaire: data.questionnaire,
                journal_id: data.journal_id,
                kaiten_card_id: data.kaiten_card_id,
                timestamp: Date.now()
            }));
            
            // Сохраняем метаданные
            this.saveMeta({
                current_step: data.current_step || 1,
                completed_steps: data.completed_steps || [],
                last_updated: Date.now()
            });
            
            // Сохраняем текущие ответы
            if (data.current_answers) {
                this.saveAnswers(data.current_answers);
            }
            
            console.log('✅ Данные анкеты сохранены в LocalStorage');
            return true;
        } catch (error) {
            console.error('❌ Ошибка сохранения в LocalStorage:', error);
            return false;
        }
    }

    /**
     * Загрузить данные анкеты из локального хранилища
     */
    loadQuestionnaireData() {
        try {
            const dataStr = localStorage.getItem(this.storageKey);
            const metaStr = localStorage.getItem(this.metaKey);
            const answersStr = localStorage.getItem(this.answersKey);
            
            if (!dataStr) return null;
            
            const data = JSON.parse(dataStr);
            const meta = metaStr ? JSON.parse(metaStr) : {};
            const answers = answersStr ? JSON.parse(answersStr) : {};
            
            return {
                ...data,
                current_step: meta.current_step || 1,
                completed_steps: meta.completed_steps || [],
                current_answers: answers
            };
        } catch (error) {
            console.error('❌ Ошибка загрузки из LocalStorage:', error);
            return null;
        }
    }

    /**
     * Сохранить ответы в локальное хранилище
     */
    saveAnswers(answers) {
        try {
            const existingAnswers = this.loadAnswers();
            const mergedAnswers = { ...existingAnswers, ...answers };
            
            localStorage.setItem(this.answersKey, JSON.stringify(mergedAnswers));
            this.updateMetaTimestamp();
            
            console.log('💾 Ответы сохранены в LocalStorage:', Object.keys(answers));
            return true;
        } catch (error) {
            console.error('❌ Ошибка сохранения ответов в LocalStorage:', error);
            return false;
        }
    }

    /**
     * Загрузить ответы из локального хранилища
     */
    loadAnswers() {
        try {
            const answersStr = localStorage.getItem(this.answersKey);
            return answersStr ? JSON.parse(answersStr) : {};
        } catch (error) {
            console.error('❌ Ошибка загрузки ответов из LocalStorage:', error);
            return {};
        }
    }

    /**
     * Сохранить метаданные (текущий шаг, завершенные шаги)
     */
    saveMeta(meta) {
        try {
            const existing = this.loadMeta();
            const merged = { ...existing, ...meta, last_updated: Date.now() };
            localStorage.setItem(this.metaKey, JSON.stringify(merged));
            return true;
        } catch (error) {
            console.error('❌ Ошибка сохранения метаданных:', error);
            return false;
        }
    }

    /**
     * Загрузить метаданные
     */
    loadMeta() {
        try {
            const metaStr = localStorage.getItem(this.metaKey);
            return metaStr ? JSON.parse(metaStr) : {};
        } catch (error) {
            console.error('❌ Ошибка загрузки метаданных:', error);
            return {};
        }
    }

    /**
     * Обновить текущий шаг
     */
    setCurrentStep(stepNumber) {
        return this.saveMeta({ current_step: parseInt(stepNumber) });
    }

    /**
     * Получить текущий шаг
     */
    getCurrentStep() {
        const meta = this.loadMeta();
        return meta.current_step || 1;
    }

    /**
     * Отметить шаг как завершенный
     */
    markStepCompleted(stepNumber) {
        const meta = this.loadMeta();
        const completedSteps = meta.completed_steps || [];
        
        if (!completedSteps.includes(stepNumber)) {
            completedSteps.push(stepNumber);
            this.saveMeta({ completed_steps: completedSteps });
        }
    }

    /**
     * Очистить локальные данные
     */
    clear() {
        localStorage.removeItem(this.storageKey);
        localStorage.removeItem(this.answersKey);
        localStorage.removeItem(this.metaKey);
        console.log('🗑️ Локальные данные анкеты очищены');
    }

    /**
     * Проверить, актуальны ли локальные данные (не старше 24 часов)
     */
    isDataFresh() {
        const meta = this.loadMeta();
        if (!meta.last_updated) return false;
        
        const dayInMs = 24 * 60 * 60 * 1000;
        return (Date.now() - meta.last_updated) < dayInMs;
    }

    /**
     * Получить все измененные ответы для синхронизации с сервером
     */
    getChangedAnswers() {
        return this.loadAnswers();
    }

    /**
     * Обновить timestamp последнего изменения
     */
    updateMetaTimestamp() {
        const meta = this.loadMeta();
        meta.last_updated = Date.now();
        localStorage.setItem(this.metaKey, JSON.stringify(meta));
    }

    /**
     * Получить статистику использования LocalStorage
     */
    getStorageStats() {
        const data = this.loadQuestionnaireData();
        const answers = this.loadAnswers();
        const meta = this.loadMeta();
        
        return {
            hasData: !!data,
            answersCount: Object.keys(answers).length,
            currentStep: meta.current_step || 1,
            lastUpdated: meta.last_updated ? new Date(meta.last_updated) : null,
            isFresh: this.isDataFresh()
        };
    }

    /**
     * Сохранить варианты ответов для всех вопросов анкеты
     */
    saveQuestionOptions(questionnaireId, options) {
        try {
            const optionsKey = `questionnaire_${questionnaireId}_options`;
            localStorage.setItem(optionsKey, JSON.stringify({
                ...options,
                timestamp: Date.now()
            }));
            
            console.log('📋 Варианты ответов сохранены в LocalStorage для анкеты', questionnaireId);
            return true;
        } catch (error) {
            console.error('❌ Ошибка сохранения вариантов ответов:', error);
            return false;
        }
    }

    /**
     * Загрузить варианты ответов из LocalStorage
     */
    loadQuestionOptions(questionnaireId) {
        try {
            const optionsKey = `questionnaire_${questionnaireId}_options`;
            const optionsStr = localStorage.getItem(optionsKey);
            
            if (!optionsStr) {
                return null;
            }
            
            const data = JSON.parse(optionsStr);
            
            // Проверяем свежесть данных (24 часа)
            const dayMs = 24 * 60 * 60 * 1000;
            if (Date.now() - data.timestamp > dayMs) {
                console.log('⚠️ Варианты ответов устарели, требуется обновление');
                return null;
            }
            
            return data;
        } catch (error) {
            console.error('❌ Ошибка загрузки вариантов ответов:', error);
            return null;
        }
    }

    /**
     * Получить варианты для конкретного вопроса с учетом зависимостей
     */
    getOptionsForQuestion(questionId, questionnaireId, dependentAnswer = null) {
        const allOptions = this.loadQuestionOptions(questionnaireId);
        if (!allOptions) {
            return [];
        }

        // Статические списки (из question_list_values)
        if (allOptions.static_lists && allOptions.static_lists[questionId]) {
            return allOptions.static_lists[questionId];
        }

        // Справочные данные (из reference_data)
        const sourceCode = allOptions.question_sources && allOptions.question_sources[questionId];
        if (sourceCode && allOptions.reference_data && allOptions.reference_data[sourceCode]) {
            const referenceOptions = allOptions.reference_data[sourceCode];
            
            // Если нет зависимости, возвращаем все варианты
            if (!dependentAnswer) {
                return referenceOptions;
            }
            
            // Фильтруем по зависимости
            return referenceOptions.filter(option => {
                const filterData = option.filter_data || {};
                return !filterData.parent_value || filterData.parent_value === dependentAnswer;
            });
        }

        return [];
    }

    /**
     * Проверить наличие зависимости у вопроса
     */
    getQuestionDependency(questionId, questionnaireId) {
        const allOptions = this.loadQuestionOptions(questionnaireId);
        return allOptions?.dependencies?.[questionId] || null;
    }
}

/**
 * Менеджер фонового сохранения в базу данных
 */
class BackgroundSaveManager {
    constructor(journalId, kaitenUserId) {
        this.journalId = journalId;
        this.kaitenUserId = kaitenUserId;
        this.saveQueue = new Set();
        this.isSaving = false;
        this.saveDelay = 2000; // 2 секунды задержки для группировки изменений
        this.saveTimeout = null;
    }

    /**
     * Добавить ответы в очередь для фонового сохранения
     */
    queueSave(answers) {
        // Добавляем ответы в очередь
        Object.keys(answers).forEach(questionId => {
            this.saveQueue.add(questionId);
        });

        // Сбрасываем таймер и устанавливаем новый
        if (this.saveTimeout) {
            clearTimeout(this.saveTimeout);
        }

        this.saveTimeout = setTimeout(() => {
            this.processSaveQueue();
        }, this.saveDelay);

        console.log(`⏳ Ответы добавлены в очередь фонового сохранения:`, Object.keys(answers));
    }

    /**
     * Обработать очередь сохранения
     */
    async processSaveQueue() {
        if (this.isSaving || this.saveQueue.size === 0) return;

        this.isSaving = true;
        console.log(`💫 Начинаем фоновое сохранение ${this.saveQueue.size} ответов...`);

        try {
            // Получаем все ответы из LocalStorage
            const localStorage = new QuestionnaireLocalStorage(this.journalId, this.kaitenUserId);
            const allAnswers = localStorage.loadAnswers();
            
            // Формируем данные только для ответов из очереди
            const answersToSave = {};
            this.saveQueue.forEach(questionId => {
                if (allAnswers[questionId]) {
                    answersToSave[questionId] = allAnswers[questionId];
                }
            });

            if (Object.keys(answersToSave).length === 0) {
                console.log('📝 Нет данных для фонового сохранения');
                this.saveQueue.clear();
                this.isSaving = false;
                return;
            }

            // Отправляем запрос на сервер
            const response = await fetch(`/api/forms/questionnaire/${this.journalId}/save`, {
                method: 'POST',
                headers: { 'Content-Type': 'application/x-www-form-urlencoded' },
                body: new URLSearchParams({
                    answers: JSON.stringify(answersToSave),
                    current_step: localStorage.getCurrentStep(),
                    kaiten_user_id: this.kaitenUserId
                })
            });

            if (response.ok) {
                console.log(`✅ Фоновое сохранение завершено успешно`);
                this.saveQueue.clear();
            } else {
                console.error(`❌ Ошибка фонового сохранения: ${response.status}`);
            }

        } catch (error) {
            console.error('❌ Ошибка при фоновом сохранении:', error);
        } finally {
            this.isSaving = false;
        }
    }

    /**
     * Принудительно сохранить все данные из LocalStorage
     */
    async forceSave() {
        const localStorage = new QuestionnaireLocalStorage(this.journalId, this.kaitenUserId);
        const allAnswers = localStorage.loadAnswers();
        
        if (Object.keys(allAnswers).length === 0) {
            console.log('📝 Нет данных для принудительного сохранения');
            return { success: true, message: 'Нет данных для сохранения' };
        }

        try {
            console.log(`💾 Принудительное сохранение ${Object.keys(allAnswers).length} ответов...`);

            const response = await fetch(`/api/forms/questionnaire/${this.journalId}/save`, {
                method: 'POST',
                headers: { 'Content-Type': 'application/x-www-form-urlencoded' },
                body: new URLSearchParams({
                    answers: JSON.stringify(allAnswers),
                    current_step: localStorage.getCurrentStep(),
                    kaiten_user_id: this.kaitenUserId
                })
            });

            if (response.ok) {
                const result = await response.json();
                console.log(`✅ Принудительное сохранение завершено:`, result);
                return { success: true, ...result };
            } else {
                throw new Error(`HTTP ${response.status}: ${response.statusText}`);
            }

        } catch (error) {
            console.error('❌ Ошибка принудительного сохранения:', error);
            return { success: false, error: error.message };
        }
    }

    /**
     * Загрузить варианты ответов с сервера и сохранить в LocalStorage
     */
    async loadQuestionOptions(questionnaireId, localStorage) {
        try {
            console.log(`🔄 Загрузка вариантов ответов для анкеты ${questionnaireId}...`);

            const response = await fetch(`/api/questionnaires/${questionnaireId}/options`);
            
            if (!response.ok) {
                throw new Error(`HTTP ${response.status}: ${response.statusText}`);
            }

            const result = await response.json();
            
            // Сохраняем в LocalStorage
            if (localStorage && localStorage.saveQuestionOptions) {
                localStorage.saveQuestionOptions(questionnaireId, result.options);
            }

            console.log('✅ Варианты ответов загружены и сохранены');
            return { success: true, options: result.options };

        } catch (error) {
            console.error('❌ Ошибка загрузки вариантов ответов:', error);
            return { success: false, error: error.message };
        }
    }

    /**
     * Получить отфильтрованные варианты ответов
     */
    async getFilteredOptions(questionnaireId, sourceCode, filterValue) {
        try {
            console.log(`🔍 Фильтрация вариантов ${sourceCode} по значению "${filterValue}"`);

            const response = await fetch(`/api/questionnaires/${questionnaireId}/options/filter`, {
                method: 'POST',
                headers: { 'Content-Type': 'application/json' },
                body: JSON.stringify({
                    source_code: sourceCode,
                    filter_value: filterValue
                })
            });

            if (!response.ok) {
                throw new Error(`HTTP ${response.status}: ${response.statusText}`);
            }

            const result = await response.json();
            console.log(`✅ Получено ${result.options.length} отфильтрованных вариантов`);
            
            return { success: true, options: result.options };

        } catch (error) {
            console.error('❌ Ошибка фильтрации вариантов:', error);
            return { success: false, error: error.message };
        }
    }
}