"""Force apply token_hash migration without IF NOT EXISTS"""
import sqlalchemy
from models.database import get_global_engine

engine = get_global_engine()

# Direct SQL without IF NOT EXISTS
sql_commands = [
    "ALTER TABLE kaitenhr.users ADD COLUMN token_hash VARCHAR(64) NULL;",
    "CREATE INDEX ix_users_token_hash ON kaitenhr.users(token_hash) WHERE token_hash IS NOT NULL;",
]

print("🔌 Connecting to database...")
with engine.connect() as conn:
    for idx, sql in enumerate(sql_commands, 1):
        try:
            print(f"\n📄 Executing command {idx}/{len(sql_commands)}...")
            print(f"   SQL: {sql[:80]}...")
            conn.execute(sqlalchemy.text(sql))
            conn.commit()
            print(f"   ✅ Success!")
        except Exception as e:
            error_str = str(e)
            if "already exists" in error_str or "duplicate column" in error_str.lower():
                print(f"   ⚠️  Already exists (skipping)")
            else:
                print(f"   ❌ Error: {e}")
                raise

print("\n✅ Migration forced successfully!")
print("\nVerifying columns...")
result = conn.execute(sqlalchemy.text(
    "SELECT column_name, data_type FROM information_schema.columns "
    "WHERE table_schema='kaitenhr' AND table_name='users' "
    "ORDER BY ordinal_position"
))
print("\nColumns in kaitenhr.users:")
for row in result:
    print(f"  - {row[0]}: {row[1]}")
