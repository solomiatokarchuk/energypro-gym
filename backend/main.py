import os
from datetime import datetime, timedelta
from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.staticfiles import StaticFiles
from fastapi.responses import FileResponse
from sqlalchemy import create_engine, Column, Integer, String, Date, DateTime, Boolean, ForeignKey
from sqlalchemy.orm import declarative_base, sessionmaker

# 1. Ініціалізація FastAPI сервера
app = FastAPI(title="EnergyPro Gym Analytics API")

# Налаштування безпеки, щоб фронтенд міг забирати дані з бекенда
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

# 2. Налаштування локальної бази даних SQLite (створиться файл gym.db)
DATABASE_URL = "sqlite:///./gym.db"
engine = create_engine(DATABASE_URL, connect_args={"check_same_thread": False})
SessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine)
Base = declarative_base()

# 3. Опис структур реляційних таблиць (Моделі даних)
class ClientProfile(Base):
    __tablename__ = "tbl_client_profiles"
    client_id = Column(Integer, primary_key=True, index=True)
    full_name = Column(String, nullable=False)
    phone_number = Column(String, unique=True, nullable=False)

class ClientSubscription(Base):
    __tablename__ = "tbl_client_subscriptions"
    sub_id = Column(Integer, primary_key=True, index=True)
    client_id = Column(Integer, ForeignKey("tbl_client_profiles.client_id"))
    start_date = Column(Date, nullable=False)
    end_date = Column(Date, nullable=False)
    is_at_churn_risk = Column(Boolean, default=False)

class AttendanceLog(Base):
    __tablename__ = "tbl_attendance_log"
    visit_id = Column(Integer, primary_key=True, index=True)
    sub_id = Column(Integer, ForeignKey("tbl_client_subscriptions.sub_id"))
    check_in_time = Column(DateTime, nullable=False)

# Створення таблиць у файлі бази даних
Base.metadata.create_all(bind=engine)

# 4. Функція автоматичного наповнення бази тестовими даними (якщо вона порожня)
def seed_test_data():
    db = SessionLocal()
    if db.query(ClientProfile).count() == 0:
        # Створюємо 4-х клієнтів
        c1 = ClientProfile(full_name="Соломія Токарчук", phone_number="+380971111111")
        c2 = ClientProfile(full_name="Валерій Хмельов", phone_number="+380972222222")
        c3 = ClientProfile(full_name="Іван Петренко", phone_number="+380973333333")
        c4 = ClientProfile(full_name="Марія Ковальчук", phone_number="+380974444444")
        db.add_all([c1, c2, c3, c4])
        db.commit()

        # Створюємо їм абонементи (активні)
        today = datetime.utcnow().date()
        s1 = ClientSubscription(client_id=1, start_date=today - timedelta(days=10), end_date=today + timedelta(days=20))
        s2 = ClientSubscription(client_id=2, start_date=today - timedelta(days=5), end_date=today + timedelta(days=25))
        s3 = ClientSubscription(client_id=3, start_date=today - timedelta(days=30), end_date=today + timedelta(days=10))
        s4 = ClientSubscription(client_id=4, start_date=today - timedelta(days=20), end_date=today + timedelta(days=15))
        db.add_all([s1, s2, s3, s4])
        db.commit()

        # Логуємо візити СКУД
        # Соломія і Валерій ходили нещодавно (активні)
        v1 = AttendanceLog(sub_id=1, check_in_time=datetime.utcnow() - timedelta(days=2))
        v2 = AttendanceLog(sub_id=2, check_in_time=datetime.utcnow() - timedelta(days=1))
        # Іван і Марія не ходили вже 18 та 20 днів відповідно (вони в зоні відтоку!)
        v3 = AttendanceLog(sub_id=3, check_in_time=datetime.utcnow() - timedelta(days=18))
        v4 = AttendanceLog(sub_id=4, check_in_time=datetime.utcnow() - timedelta(days=20))
        db.add_all([v1, v2, v3, v4])
        db.commit()
    db.close()

seed_test_data()

# 5. Веб-ендпоінт (Електронна точка доступу) для розрахунку Churn Rate
@app.get("/api/analytics/churn")
def get_churn_analytics():
    db = SessionLocal()
    current_date = datetime.utcnow()
    critical_days = 14
    
    active_subs = db.query(ClientSubscription).all()
    total_active = len(active_subs)
    
    if total_active == 0:
        return {"churn_percent": 0, "risk_count": 0, "recommendations": []}
        
    risk_count = 0
    recommendations = []
    
    for sub in active_subs:
        # Знаходимо останній візит для кожного абонементу
        last_visit = db.query(AttendanceLog).filter(AttendanceLog.sub_id == sub.sub_id).order_by(AttendanceLog.check_in_time.desc()).first()
        
        if last_visit:
            inactive_days = (current_date - last_visit.check_in_time).days
        else:
            inactive_days = (current_date - datetime.combine(sub.start_date, datetime.min.time())).days
            
        # Якщо не був понад 14 днів — маркуємо як ризик відтоку
        if inactive_days >= critical_days:
            sub.is_at_churn_risk = True
            risk_count += 1
            client = db.query(ClientProfile).filter(ClientProfile.client_id == sub.client_id).first()
            recommendations.append({
                "name": client.full_name,
                "phone": client.phone_number,
                "inactive_days": inactive_days
            })
        else:
            sub.is_at_churn_risk = False
            
    db.commit()
    churn_percent = (risk_count / total_active) * 100
    db.close()
    
    return {
        "total_active_clients": total_active,
        "risk_clients_count": risk_count,
        "churn_prediction_percent": round(churn_percent, 2),
        "alert_trigger": True if churn_percent > 15.0 else False,
        "recommendations": recommendations
    }
from pydantic import BaseModel

# Схема для прийому даних з форми сайту
class ClientCreateSchema(BaseModel):
    full_name: str
    phone_number: str

# Ендпоінт для отримання ВСІХ клієнтів з бази даних
@app.get("/api/clients/all")
def get_all_clients():
    db = SessionLocal()
    clients = db.query(ClientProfile).all()
    result = [{"client_id": c.client_id, "full_name": c.full_name, "phone_number": c.phone_number} for c in clients]
    db.close()
    return result

# Ендпоінт для додавання нового клієнта через форму "Оформлення"
@app.post("/api/clients/add")
def add_new_client(client_data: ClientCreateSchema):
    db = SessionLocal()
    
    # Створюємо профіль клієнта
    new_client = ClientProfile(full_name=client_data.full_name, phone_number=client_data.phone_number)
    db.add(new_client)
    db.commit()
    db.refresh(new_client)
    
    # Автоматично створюємо йому абонемент і візит сьогодні, щоб він вважався активним
    today = datetime.utcnow().date()
    new_sub = ClientSubscription(client_id=new_client.client_id, start_date=today, end_date=today + timedelta(days=30))
    db.add(new_sub)
    db.commit()
    db.refresh(new_sub)
    
    new_visit = AttendanceLog(sub_id=new_sub.sub_id, check_in_time=datetime.utcnow())
    db.add(new_visit)
    db.commit()
    
    db.close()
    return {"status": "success", "client_id": new_client.client_id}
# --- ІНТЕГРАЦІЯ ФРОНТЕНДУ ---

# Визначаємо шлях до папки frontend (вона лежить на рівень вище за backend)
BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
FRONTEND_DIR = os.path.join(BASE_DIR, 'frontend')

# Якщо у тебе колись з'являться картинки або CSS, вони будуть роздаватися звідси
app.mount("/static", StaticFiles(directory=FRONTEND_DIR), name="static")

# Коли користувач заходить на головну сторінку, повертаємо наш index.html
@app.get("/")
async def serve_frontend():
    return FileResponse(os.path.join(FRONTEND_DIR, 'index.html'))
if __name__ == "__main__":
    import uvicorn
    uvicorn.run("main:app", host="127.0.0.1", port=8000, reload=True)