## Отправка образа в приватный Docker Hub (`https://registry.example.com/`)

Выполните следующие шаги из папки `src`:

---

### 1. Соберите образ

**Обычная сборка:**

```powershell
docker build -t kaiten-hr-addon:local .
```

**Если нужно пересобрать всё с нуля (без использования кэша и с повторным копированием файлов):**

```powershell
docker build --no-cache -t kaiten-hr-addon:local .
```

---

### 2. Присвойте тег для вашего реестра

```powershell
docker tag kaiten-hr-addon:local registry.example.com/kaiten-hr-addon:latest
```

---

### 3. Войдите в реестр (если требуется)

```powershell
docker login registry.example.com
```

Введите ваш логин и пароль при запросе.

---

### 4. Отправьте образ в реестр

```powershell
docker push registry.example.com/kaiten-hr-addon:latest
```

После успешной отправки образ появится в вашем приватном реестре.

---

### 5. Используйте образ в `docker-compose.prod.yml`

```yaml
image: registry.example.com/kaiten-hr-addon:latest
```

Теперь ваш образ доступен в реестре и может быть развёрнут на сервере.
