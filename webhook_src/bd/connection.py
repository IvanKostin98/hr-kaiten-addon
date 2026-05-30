import pandas as pd
import os
import asyncpg
import psycopg
from loguru import logger
from dotenv import load_dotenv

load_dotenv()

class ConnectionPG_async:
    """Универсальный класс для подключения к PG"""
    def __init__(self, host=os.getenv('POSTGRES_HOST'), port=os.getenv('POSTGRES_PORT'), database=os.getenv('POSTGRES_DB'), user=os.getenv('POSTGRES_USER'), password=os.getenv('POSTGRES_PASSWORD')):
        """Дефолтное подключение проставил, бд можно поменять"""
        self.host = host
        self.port = port
        self.database = database
        self.user = user
        self.password = password
        self.connection = None

    async def __aenter__(self):
        try:
            self.connection = await asyncpg.connect(
                host=self.host,
                port=self.port,
                database=self.database,
                user=self.user,
                password=self.password
            )
            # Возвращаем само подключение, чтобы иметь доступ к его методам
            return self.connection
        except Exception as e:
            logger.error(f"Ошибка при подключении: {e}")
            raise  # проброс исключения дальше


    async def __aexit__(self, exc_type, exc, tb):
        if self.connection:
            try:
                await self.connection.close()
            except Exception as e:
                logger.error(f"Ошибка при закрытии соединения: {e}")

    async def fetch(self, sql, *args):
        if not self.connection:
            logger.info(f"Нет активного соединения для выполнения запроса.")
            raise RuntimeError("Нет активного соединения для выполнения запроса.")
        try:
            return await self.connection.fetch(self, sql, *args)
        except Exception as e:
            logger.error(f"Ошибка при выполнении запроса: {e}")
            raise


class ConnectionPG_sync:
    """Синхронный класс для подключения к PG с psycopg3"""
    
    def __init__(self, 
                 host=os.getenv('POSTGRES_HOST'), 
                 port=os.getenv('POSTGRES_PORT'), 
                 database=os.getenv('POSTGRES_DB'), 
                 user=os.getenv('POSTGRES_USER'), 
                 password=os.getenv('POSTGRES_PASSWORD')):
        """Дефолтное подключение проставил, бд можно поменять"""
        self.host = host
        self.port = port
        self.database = database
        self.user = user
        self.password = password
        self.connection = None

    def __enter__(self):
        """Контекстный менеджер для подключения"""
        try:
            self.connection = psycopg.connect(
                host=self.host,
                port=self.port,
                dbname=self.database,
                user=self.user,
                password=self.password
            )
            return self.connection
        except Exception as e:
            logger.error(f"Ошибка при подключении: {e}")
            raise

    def __exit__(self, exc_type, exc, tb):
        """Закрытие подключения при выходе из контекста"""
        if self.connection:
            try:
                self.connection.close()
            except Exception as e:
                logger.error(f"Ошибка при закрытии соединения: {e}")


class ConnectionPG_methods():
    @staticmethod
    async def PG_dql(sql, *args):
        """Выполняет асинхронный SELECT-запрос и возвращает результат в виде DataFrame"""
        try:
            async with ConnectionPG_async() as db:
                result = await db.fetch(sql, *args)
                # Преобразуем список Record в список словарей
                records = [dict(record) for record in result]
                # Создаем DataFrame из списка словарей
                df = pd.DataFrame(records)
                return df
        except Exception as e:
            logger.error(f"Ошибка: {e}, при выполнении запроса:  {sql}")
            raise
    
    @staticmethod
    def PG_dql_sync(sql, *args):
        """Выполняет синхронный SELECT-запрос и возвращает результат в виде DataFrame"""
        try:
            with ConnectionPG_sync() as db:
                with db.cursor() as cursor:
                    cursor.execute(sql, args)
                    
                    # Получаем названия колонок
                    columns = [desc.name for desc in cursor.description]
                    # Получаем данные
                    result = cursor.fetchall()
                    
                    # Преобразуем в DataFrame
                    df = pd.DataFrame(result, columns=columns)
                    return df
                    
        except Exception as e:
            logger.error(f"Ошибка: {e}, при выполнении запроса: {sql}")
            raise

    @staticmethod
    async def PG_executemany(sql, args_list):
        """Выполняет асинхронную пакетную вставку/обновление/удаление с executemany"""
        try:
            async with ConnectionPG_async() as db:
                await db.executemany(sql, args_list)
        except Exception as e:
            logger.error(f"Ошибка: {e}, при выполнении executemany:  {sql}")