from pptx import Presentation
from loguru import logger
from datetime import datetime
import os
import subprocess
from typing import List, Tuple, Optional, Dict
import sys
import shutil
from pydantic import BaseModel, Field, field_validator
from transliterate import translit
from pptx.util import Pt, Inches
from pptx.enum.text import PP_ALIGN
from pptx.dml.color import RGBColor

class OfferData(BaseModel):
    """Модель данных для генерации предложения о работы"""
    
    # Основные параметры
    who_full: str = Field(..., description="Полное ФИО кандидата")
    gender: str = Field(..., pattern='^(m|w)$', description="Пол: m - мужской, w - женский")
    ul_predl: str = Field(..., description="Юридическое лицо, которое делает предложение")
    dolz: str = Field(..., description="Должность")
    podr: str = Field(..., description="Подразделение")
    city: str = Field(..., description="Город")
    grafik_raboti: str = Field(..., description="График работы")
    srok_deystvia: str = Field(..., description="Срок действия договора")
    ispitatelniy: str = Field(..., description="Испытательный срок")
    podchinenie: str = Field(..., description="Административное подчинение")
    
    # Финансовые
    oklad: int = Field(..., ge=0, description="Оклад")
    valuta: str = Field(default="RUB", description="Валюта")
    sovokupny_dohod: int = Field(..., ge=0, description="Совокупный доход")
    
    # Опциональные
    sin_dolz: str = Field(default="", description="Синоним должности")
    address: str = Field(default="", description="Адрес")
    podchinenie_func: str = Field(default="", description="Функциональное подчинение")
    rk_procent: int = Field(default=0, ge=0, le=100, description="Процент РК")
    sn_procent: int = Field(default=0, ge=0, le=100, description="Процент СН")
    oklad_s_rk_i_sn: int = Field(default=0, ge=0, description="Оклад с РК и СН")
    
    # Компенсации
    org_tech: int = Field(default=0, ge=0, description="Компенсация за оргтехнику")
    mobile: int = Field(default=0, ge=0, description="Компенсация мобильной связи")
    rent: int = Field(default=0, ge=0, description="Компенсация аренды")
    rent_limit: int = Field(default=0, ge=0, description="Лимит компенсации аренды")
    minutes: int = Field(default=0, ge=0, description="Минуты связи")
    sms: int = Field(default=0, ge=0, description="SMS")
    internet: int = Field(default=0, ge=0, description="Интернет (Гб)")
    
    # Подписи
    signatures: List[Tuple[str, str]] = Field(default_factory=list, description="Подписи")
    data_priema: str = Field(default="", description="Дата приема")
    
    # Страницы
    pages: List[int] = Field(default=[1, 2], description="Номера страниц для включения")
    
    @field_validator('pages')
    @classmethod
    def validate_pages(cls, v):
        if len(v) != 2 or 1 not in v:
            raise ValueError("Должна быть выбрана страница 1 и одна дополнительная страница (2, 3 или 4)")
        if not all(p in [1, 2, 3, 4] for p in v):
            raise ValueError("Допустимые номера страниц: 1, 2, 3, 4")
        return v
    
    @field_validator('gender')
    @classmethod
    def validate_gender(cls, v):
        if v not in ['m', 'w']:
            raise ValueError('Пол должен быть "m" (мужской) или "w" (женский)')
        return v


class OfferGenerator:
    def __init__(self, template_path: str = None):
        """Инициализация генератора предложений"""
        script_dir = os.path.dirname(os.path.abspath(__file__))
        
        if template_path is None:
            self.template_path = os.path.join(script_dir, "pattern_files", "successful.pptx")
        else:
            if not os.path.isabs(template_path):
                self.template_path = os.path.join(script_dir, template_path)
            else:
                self.template_path = template_path
        
        if not os.path.exists(self.template_path):
            raise FileNotFoundError(f"Шаблон не найден: {self.template_path}")
        
        self.output_dir = os.path.join(script_dir, "final_files")
        os.makedirs(self.output_dir, exist_ok=True)

    def generate_offer(self, offer_data: OfferData) -> str:
        """Генерирует предложение о работе в PDF"""
        
        # Автозаполнение полей
        pol_cheloveka, gotov_gotova = self._get_gender_data(offer_data.gender)
        whoshort = self._get_short_name(offer_data.who_full)
        address = offer_data.address or f"г. {offer_data.city}"
        sin_dolz = offer_data.sin_dolz or offer_data.dolz

        # Создаем копию шаблона
        file_name = self._generate_filename(offer_data.who_full)
        pptx_path = os.path.join(self.output_dir, f"{file_name}.pptx")
        shutil.copy2(self.template_path, pptx_path)
        
        # Загружаем копию
        prs = Presentation(pptx_path)
        
        # Удаляем ненужные страницы
        self._remove_unwanted_pages(prs, offer_data.pages)
        
        # Заполняем первую страницу
        self._fill_page_1_template(prs.slides[0], {
            'who_full': offer_data.who_full,
            'pol_cheloveka': pol_cheloveka,
            'whoshort': whoshort,
            'ul_predl': offer_data.ul_predl,
            'dolz': offer_data.dolz,
            'sin_dolz': sin_dolz,
            'podr': offer_data.podr,
            'city': offer_data.city,
            'address': address,
            'grafik_raboti': offer_data.grafik_raboti,
            'srok_deystvia': offer_data.srok_deystvia,
            'ispitatelniy': offer_data.ispitatelniy,
            'podchinenie': offer_data.podchinenie,
            'podchinenie_func': offer_data.podchinenie_func,
            'oklad': offer_data.oklad,
            'valuta': offer_data.valuta,
            'rk_procent': offer_data.rk_procent,
            'sn_procent': offer_data.sn_procent,
            'oklad_s_rk_i_sn': offer_data.oklad_s_rk_i_sn,
            'sovokupny_dohod': offer_data.sovokupny_dohod,
            'org_tech': offer_data.org_tech,
            'mobile': offer_data.mobile,
            'rent': offer_data.rent,
            'rent_limit': offer_data.rent_limit,
            'minutes': offer_data.minutes,
            'sms': offer_data.sms,
            'internet': offer_data.internet,
            'data_priema': offer_data.data_priema,
            'gotov_gotova': gotov_gotova,
            'signatures': offer_data.signatures
        })

        # Сохраняем и конвертируем
        return self._save_and_convert(prs, pptx_path, file_name)

    def _get_gender_data(self, gender: str) -> Tuple[str, str]:
        """Возвращает обращение в зависимости от пола"""
        gender_map = {
            'w': ('Уважаемая', 'Готова'),
            'm': ('Уважаемый', 'Готов')
        }
        return gender_map.get(gender, ('Уважаемый', 'Готов'))

    def _get_short_name(self, who_full: str) -> str:
        """Извлекает короткое имя из полного"""
        parts = who_full.split()
        return parts[1] if len(parts) > 1 else parts[0]

    def _remove_unwanted_pages(self, prs, pages: List[int]):
        """Удаляет ненужные страницы из презентации"""
        slides_to_keep = [p - 1 for p in pages]
        
        for i in range(len(prs.slides) - 1, -1, -1):
            if i not in slides_to_keep:
                xml_slides = prs.slides._sldIdLst
                xml_slides.remove(xml_slides[i])

    def _fill_page_1_template(self, slide, data: Dict):
        """Заполняет первую страницу данными"""
        # Находим основной текстовый блок
        text_shapes = []
        for shape in slide.shapes:
            if hasattr(shape, "text") and shape.text and "ПРЕДЛОЖЕНИЕ О РАБОТЕ" not in shape.text:
                text_shapes.append(shape)
        
        if text_shapes:
            self._fill_textbox_with_table(text_shapes[0], data)
        else:
            self._create_textbox_with_table(slide, data)

    def _fill_textbox_with_table(self, text_shape, data: Dict):
        """Заполняет текстовый блок с таблицей"""
        text_frame = text_shape.text_frame
        text_frame.clear()
        
        # Добавляем основной текст до таблицы
        basic_lines = self._get_basic_lines(data)
        
        for field_parts in basic_lines:
            p = text_frame.add_paragraph()
            
            for part_type, part_text in field_parts:
                run = p.add_run()
                run.text = part_text
                run.font.size = Pt(9)
                run.font.bold = (part_type == 'bold')

    def _create_textbox_with_table(self, slide, data: Dict):
        """Создает текстовый блок с таблицей"""
        left = Inches(0.8)
        top = Inches(1.5)
        width = Inches(8)
        height = Inches(5)
        
        textbox = slide.shapes.add_textbox(left, top, width, height)
        text_frame = textbox.text_frame
        
        # Добавляем основной текст до таблицы
        basic_lines = self._get_basic_lines(data)
        
        for field_parts in basic_lines:
            p = text_frame.add_paragraph()
            
            for part_type, part_text in field_parts:
                run = p.add_run()
                run.text = part_text
                run.font.size = Pt(9)
                run.font.bold = (part_type == 'bold')
        
        # Создаем таблицу после основного текста с минимальным отступом
        table_top = top + height + Inches(-0.5)  # Еще уменьшили отступ
        table_height = self._create_salary_table(slide, data, table_top)
        
        # Добавляем контент после таблицы с правильным отступом
        content_top = table_top + table_height + Inches(0.4)
        self._add_content_after_table(slide, data, content_top)

    def _add_content_after_table(self, slide, data: Dict, top: Inches):
        """Добавляет контент после таблицы (пакеты связи и подпись)"""
        left = Inches(0.9)
        width = Inches(7)
        
        # Создаем текстовый блок для контента после таблицы
        textbox = slide.shapes.add_textbox(left, top, width, Inches(2))
        text_frame = textbox.text_frame
        text_frame.word_wrap = True
        
        # Добавляем информацию о пакетах связи
        p1 = text_frame.add_paragraph()
        p1.alignment = PP_ALIGN.LEFT
        
        run1 = p1.add_run()
        run1.text = "* Пакет минут (вся РФ) "
        run1.font.size = Pt(9)
        run1.font.bold = True
        
        run2 = p1.add_run()
        run2.text = f"{data['minutes']} / "
        run2.font.size = Pt(9)
        run2.font.bold = False
        
        run3 = p1.add_run()
        run3.text = "пакет смс (вся РФ) "
        run3.font.size = Pt(9)
        run3.font.bold = True
        
        run4 = p1.add_run()
        run4.text = f"{data['sms']} / "
        run4.font.size = Pt(9)
        run4.font.bold = False
        
        run5 = p1.add_run()
        run5.text = "пакет интернета (вся РФ) "
        run5.font.size = Pt(9)
        run5.font.bold = True
        
        run6 = p1.add_run()
        run6.text = f"{data['internet']} Гб"
        run6.font.size = Pt(9)
        run6.font.bold = False
        
        # Пустая строка
        p2 = text_frame.add_paragraph()
        p2.alignment = PP_ALIGN.LEFT
        
        # Блок подписи
        p3 = text_frame.add_paragraph()
        p3.alignment = PP_ALIGN.LEFT
        
        run7 = p3.add_run()
        run7.text = "Принимаю предложение:"
        run7.font.size = Pt(9)
        run7.font.bold = True
        
        # Линия для подписи и даты
        p4 = text_frame.add_paragraph()
        p4.alignment = PP_ALIGN.LEFT
        
        run8 = p4.add_run()
        run8.text = "________________________________ Дата: _______________"
        run8.font.size = Pt(9)
        run8.font.bold = False
        
        # Подпись
        p5 = text_frame.add_paragraph()
        p5.alignment = PP_ALIGN.LEFT
        
        run9 = p5.add_run()
        run9.text = "Подпись"
        run9.font.size = Pt(9)
        run9.font.bold = False
        
        # Готов приступить к работе
        p6 = text_frame.add_paragraph()
        p6.alignment = PP_ALIGN.LEFT
        
        run10 = p6.add_run()
        run10.text = f"{data['gotov_gotova']} приступить к работе с «___» ______________ 202_ года"
        run10.font.size = Pt(9)
        run10.font.bold = True

    def _create_salary_table(self, slide, data: Dict, top: Inches) -> Inches:
        """Создает таблицу с зарплатой и возвращает ее высоту"""
        left = Inches(0.9)
        width = Inches(3.5)
        row_height = Inches(0.25)  # Увеличим высоту строк
        
        # Количество строк
        rows_count = 11
        
        # Создаем таблицу
        table_height = row_height * rows_count
        table_shape = slide.shapes.add_table(
            rows=rows_count, 
            cols=2, 
            left=left, 
            top=top, 
            width=width, 
            height=table_height
        )
        table = table_shape.table
        
        # Настраиваем ширину колонок
        table.columns[0].width = Inches(4.2)
        table.columns[1].width = Inches(1.5)
        
        # Цвета
        HEADER_BG = RGBColor(230, 240, 255)
        HEADER_TEXT = RGBColor(0, 51, 102)
        ROW_BG1 = RGBColor(245, 248, 255)
        ROW_BG2 = RGBColor(255, 255, 255)
        ACCENT_BG = RGBColor(200, 220, 255)
        TEXT_COLOR = RGBColor(0, 0, 0)
        
        # Данные таблицы
        rows_data = [
            ("Оклад, Руб./Месяц", f"{data['oklad']:,}".replace(',', ' '), False, ACCENT_BG),
            ("Рабочий коэффициент, %", f"{data['rk_procent']}", False, ROW_BG1),
            ("Северная надбавка/доплата, %", f"{data['sn_procent']}", False, ROW_BG2),
            ("Оклад, Руб./Месяц с учетом РК и СН", f"{data['oklad_s_rk_i_sn']:,}".replace(',', ' '), True, ACCENT_BG),
            ("Совокупный доход в месяц руб.", f"{data['sovokupny_dohod']:,}".replace(',', ' '), True, ACCENT_BG),
            ("Компенсация за использование оргтехники", f"{data['org_tech']}", False, ROW_BG1),
            ("Компенсация мобильной связи руб./месяц", f"{data['mobile']}", False, ROW_BG2),
            ("Компенсация питания руб./раб./день", "87", False, ROW_BG1),
            ("Компенсация аренды квартиры", f"{data['rent']}", False, ROW_BG2),
            ("Компенсация аренды квартиры, лимит (*первые 2 года работы в компании выплачивается 100% установленного лимита, 3 год работы 50% от установленного лимита)", f"{data['rent_limit']}", False, ROW_BG1),
        ]
        
        # Заголовок таблицы
        self._set_cell_with_black_borders(table, 0, 0, "Структура заработной платы", 
                            bg_color=HEADER_BG, text_color=HEADER_TEXT, 
                            bold=True, font_size=10, alignment=PP_ALIGN.CENTER)
        self._set_cell_with_black_borders(table, 0, 1, "Суммы (с учетом НДФЛ)", 
                            bg_color=HEADER_BG, text_color=HEADER_TEXT, 
                            bold=True, font_size=10, alignment=PP_ALIGN.CENTER)
        
        # Данные таблицы
        for i, (col1_text, col2_text, is_bold, bg_color) in enumerate(rows_data, 1):
            self._set_cell_with_black_borders(table, i, 0, col1_text, 
                                bg_color=bg_color, text_color=TEXT_COLOR,
                                bold=is_bold, font_size=9, alignment=PP_ALIGN.LEFT)
            self._set_cell_with_black_borders(table, i, 1, col2_text, 
                                bg_color=bg_color, text_color=TEXT_COLOR,
                                bold=is_bold, font_size=9, alignment=PP_ALIGN.RIGHT)

        return table_height

    def _set_cell_with_black_borders(self, table, row, col, text, bg_color, text_color, bold=False, font_size=9, alignment=PP_ALIGN.LEFT):
        """Устанавливает ячейку с черными границами"""
        cell = table.cell(row, col)
        cell.text = text
        
        # Устанавливаем цвет фона
        if bg_color:
            cell.fill.solid()
            cell.fill.fore_color.rgb = bg_color
        
        # Форматируем текст
        for paragraph in cell.text_frame.paragraphs:
            paragraph.alignment = alignment
            paragraph.space_after = Pt(0)
            paragraph.space_before = Pt(0)
            paragraph.line_spacing = 1.0
            
            for run in paragraph.runs:
                run.font.size = Pt(font_size)
                run.font.bold = bold
                run.font.color.rgb = text_color
                run.font.name = 'Arial'
        
        # Устанавливаем черные границы через низкоуровневый доступ
        tc = cell._tc
        tcPr = tc.get_or_add_tcPr()
        
        # Создаем границы для всех сторон
        for border_name in ['top', 'bottom', 'left', 'right']:
            border_el = self._create_border_element(border_name)
            # Удаляем старую границу если есть
            for old_border in tcPr.findall(f'{{{tcPr.nsmap["a"]}}}{border_name}'):
                tcPr.remove(old_border)
            # Добавляем новую черную границу
            tcPr.append(border_el)

    def _create_border_element(self, border_name):
        """Создает элемент черной границы"""
        from pptx.oxml.xmlchemy import OxmlElement
        
        border_el = OxmlElement(f'a:{border_name}')
        border_el.set('w', '12700')  # Толщина в EMU (примерно 1 pt)
        
        # Создаем элемент solidFill
        solidFill = OxmlElement('a:solidFill')
        
        # Создаем элемент rgbColor
        rgbColor = OxmlElement('a:srgbClr')
        rgbColor.set('val', '000000')  # Черный цвет в HEX
        
        solidFill.append(rgbColor)
        border_el.append(solidFill)
        
        return border_el

    def _get_basic_lines(self, data: Dict) -> List[List[Tuple[str, str]]]:
        """Возвращает список строк до таблицы"""
        lines = []
        
        # Пустая строка после заголовка
        lines.append([('normal', '')])
        
        # Основные поля с разделением
        lines.extend([
            [('bold', 'Кому: '), ('normal', data['who_full'])],
            [('normal', '')],
            [('bold', f"{data['pol_cheloveka']} {data['whoshort']},")],
            [('normal', '')],
            [('bold', f"{data['ul_predl']} предлагает Вам должность: "), ('normal', data['dolz'])],
            [('normal', '')],
            [('bold', 'Синоним должности: '), ('normal', data['sin_dolz'])],
            [('normal', '')],
            [('bold', 'Подразделение: '), ('normal', data['podr'])],
            [('normal', '')],
            [('bold', 'Место работы (город базирования): '), ('normal', data['city'])],
            [('normal', '')],
            [('bold', 'Адрес: '), ('normal', data['address'])],
            [('normal', '')],
            [('bold', 'График работы: '), ('normal', data['grafik_raboti'])],
            [('normal', '')],
            [('bold', 'Срок действия трудового договора: '), ('normal', data['srok_deystvia'])],
            [('normal', '')],
            [('bold', 'Испытательный срок: '), ('normal', data['ispitatelniy'])],
            [('normal', '')],
            [('bold', 'Подчинение административное: '), ('normal', data['podchinenie'])],
            [('normal', '')],
            [('bold', 'Подчинение функциональное: '), ('normal', data['podchinenie_func'])],
            [('normal', '')],
            [('normal', '')],  # Одна пустая строка перед таблицей
        ])
        
        return lines

    def _generate_filename(self, who_full: str) -> str:
        """Генерирует имя файла с использованием транслитерации"""
        try:
            name_eng = translit(who_full, 'ru', reversed=True)
            name_eng = name_eng.replace(' ', '_').replace("'", "").replace('"', '')
        except:
            name_eng = who_full.replace(' ', '_')
        
        timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
        return f"{name_eng}_{timestamp}"

    def _save_and_convert(self, prs, pptx_path: str, file_name: str) -> str:
        """Сохраняет PPTX и конвертирует в PDF"""
        pdf_path = os.path.join(self.output_dir, f"{file_name}.pdf")
        
        prs.save(pptx_path)
        logger.info(f"PPTX сохранен: {pptx_path}")
        
        try:
            if sys.platform == "win32":
                pdf_path = self._convert_with_powerpoint(pptx_path, pdf_path)
            else:
                pdf_path = self._convert_with_libreoffice(pptx_path, pdf_path)
            
            if os.path.exists(pdf_path):
                os.remove(pptx_path)
                logger.success(f"PDF сгенерирован: {pdf_path}")
                return pdf_path
            else:
                return pptx_path
                
        except Exception as e:
            logger.error(f"Ошибка конвертации: {e}")
            return pptx_path

    def _convert_with_powerpoint(self, pptx_path: str, pdf_path: str) -> str:
        """Конвертация через PowerPoint (Windows)"""
        try:
            import comtypes.client
            
            powerpoint = comtypes.client.CreateObject("PowerPoint.Application")
            powerpoint.Visible = 1
            
            presentation = powerpoint.Presentations.Open(os.path.abspath(pptx_path))
            presentation.SaveAs(os.path.abspath(pdf_path), 32)
            presentation.Close()
            powerpoint.Quit()
            
            return pdf_path if os.path.exists(pdf_path) else pptx_path
            
        except Exception as e:
            logger.warning(f"PowerPoint недоступен: {e}")
            return self._convert_with_libreoffice(pptx_path, pdf_path)

    def _convert_with_libreoffice(self, pptx_path: str, pdf_path: str) -> str:
        """Конвертация через LibreOffice"""
        try:
            cmd = [
                'libreoffice', '--headless', '--convert-to', 'pdf',
                '--outdir', os.path.dirname(pdf_path), pptx_path
            ]
            
            result = subprocess.run(cmd, capture_output=True, text=True, timeout=30)
            
            if result.returncode == 0:
                return pdf_path
            else:
                raise Exception(f"LibreOffice error: {result.stderr}")
                
        except Exception as e:
            raise Exception(f"LibreOffice недоступен: {e}")

if __name__ == "__main__":
    generator = OfferGenerator()
    
    offer_data = OfferData(
        who_full="Петров Пётр Петрович",
        gender="m",
        ul_predl='ООО Example Factory',
        dolz="Начальник отдела",
        podr="Дирекция по операциям//Отдел разработки",
        city="Ангарск",
        address="г. Примерск, ул. Примерная, д.1 (БЦ Example)",
        grafik_raboti="понедельник - четверг 08:30 - 17:30, пятница 08:30 - 16:30",
        srok_deystvia="Постоянный",
        ispitatelniy="три месяца", 
        podchinenie="Начальник департамента",
        podchinenie_func="Директор по операциям",
        oklad=2874,
        valuta="RUB",
        sovokupny_dohod=4598,
        rk_procent=30,
        sn_procent=30,
        oklad_s_rk_i_sn=4598,
        org_tech=400,
        mobile=440,
        rent=333,
        rent_limit=333,
        minutes=4000,
        sms=4000,
        internet=20,
        signatures=[
            ("Иванов Иван Иванович", "Бизнес-партнер по управлению персоналом"),
        ],
        data_priema="12.03.2025",
        pages=[1, 2]
    )
    
    result = generator.generate_offer(offer_data)
    print(f"Результат: {result}")