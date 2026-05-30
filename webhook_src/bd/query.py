class QueryPG:
    def __init__(self):
        self.query_email_city_location = """    SELECT email, COALESCE(city, location) AS city_location
                                                FROM hr_demo.employees 
                                                WHERE email IS NOT NULL AND email = ANY($1)"""
        
        self.query_calendar = """SELECT
                                    year_astr AS "Год",
                                    LOWER(month_name_ru) AS "Месяц",
                                    date_astr as "Дата",
                                    is_holiday as "Праздник"
                                FROM hr_demo.ref_calendar_dates
                                WHERE is_holiday = True
                                    AND year_astr BETWEEN EXTRACT(YEAR FROM CURRENT_DATE)
                                                    AND EXTRACT(YEAR FROM CURRENT_DATE) + 1
                                ORDER BY date_astr;"""
        
        self.query_employees_emails = """SELECT name, mail, manager, whencreated
                                        FROM hr_demo.ref_users
                                        WHERE whencreated >= CURRENT_DATE - INTERVAL '3 months'
                                        OR whencreated > CURRENT_TIMESTAMP
                                        ORDER BY whencreated DESC;"""