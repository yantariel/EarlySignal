import streamlit as st
import subprocess, sys, json, os
from pathlib import Path
from html import escape

BASE = Path(__file__).resolve().parent
RESULTS = BASE/'results'

st.set_page_config(page_title="Диагностика ГТД", layout="wide")

st.markdown("""
<style>
    :root {
        --gazprom-blue: #0079BA;
        --gazprom-dark: #052F5B;
        --paper: #FDFDFD;
        --orange: #FF9900;
        --lime: #99CC00;
        --yellow: #FFCC00;
        --cyan: #00CCF5;
        --purple: #800080;
        --mint: #CCFFCC;
    }
    .stApp, [data-testid="stHeader"] {
        background: var(--paper);
        color: var(--gazprom-dark);
    }
    [data-testid="stSidebar"] {
        background: #EFF7FC;
        border-right: 1px solid #DCE9F3;
    }
    .block-container {
        max-width: 1200px;
        padding-top: 3rem;
    }
    .project-heading {
        background: var(--gazprom-dark);
        border-top: 5px solid var(--cyan);
        border-radius: 0 0 12px 12px;
        padding: clamp(1.25rem, 4vw, 2.5rem);
        margin-bottom: 1.15rem;
    }
    .project-heading p {
        color: #C8E8F7;
        margin: 0 0 .6rem;
        font-size: .85rem;
        font-weight: 650;
    }
    .project-heading h1 {
        color: var(--paper);
        margin: 0;
        padding: 0;
        font-size: clamp(1.65rem, 3.5vw, 2.6rem);
        line-height: 1.15;
    }
    .stButton > button {
        width: 100%;
        min-height: 3rem;
        background: var(--gazprom-dark) !important;
        color: var(--paper) !important;
        border: 0;
        border-radius: 8px;
        font-weight: 650;
    }
    .stButton > button:hover {
        background: #006CA6 !important;
    }
    .stButton > button:focus-visible {
        outline: 3px solid var(--cyan);
        outline-offset: 3px;
    }
    .stTabs [role="tab"] {
        color: var(--gazprom-dark);
    }
    .stTabs [role="tab"][aria-selected="true"] {
        color: var(--gazprom-dark);
        font-weight: 700;
        box-shadow: inset 0 -3px var(--gazprom-blue);
    }
    .stTabs [data-baseweb="tab-highlight"] {
        background-color: var(--gazprom-blue);
    }
    [data-testid="stMetric"] {
        background: #EFF7FC;
        border: 1px solid #DCE9F3;
        border-radius: 8px;
        padding: .8rem 1rem;
    }
    [data-testid="stMetricValue"] {
        color: var(--gazprom-dark);
        font-size: 1.85rem;
        font-weight: 750;
    }
    h1, h2, h3 {
        color: var(--gazprom-dark);
    }
    .case-status {
        background: #EFF7FC;
        border-left: 5px solid var(--gazprom-blue);
        border-radius: 6px;
        padding: .7rem 1rem;
        color: var(--gazprom-dark);
    }
    .case-status--warning {
        background: #FFF4DC;
        border-left-color: var(--orange);
    }
</style>
<div class="project-heading">
    <p>Кейс № 9 · Команда № 17 · Ранний Сигнал</p>
    <h1>Раннее выявление повреждений подшипников опор ГТД</h1>
</div>
""", unsafe_allow_html=True)

tab1, tab2, tab3 = st.tabs(["Запуск", "Загрузить новые данные", "Методика и ограничения"])

with tab1:
    col_btn, col_info = st.columns([1, 2])

    with col_btn:
        if st.button("Запустить анализ"):
            with st.spinner("Пожалуйста, подождите."):
                cmd=[sys.executable,'detect.py','--data',str(BASE),'--out',str(RESULTS)]
                result = subprocess.run(cmd, capture_output=True, text=True, cwd=str(BASE))  # cwd=проект, --data=корень с xlsx

                if result.returncode != 0:
                    st.error("Ошибка при работе алгоритма")
                    st.code(result.stderr)
                else:
                    st.success("Анализ завершен")
                    st.session_state['analyzed'] = True

    with col_info:
        st.info("Нажмите, чтобы запустить обработку xlsx-файлов из корня проекта (`Обучающая выборка.xlsx`, `КС-1.xlsx`, `КС-2.xlsx`).")

    if st.session_state.get('analyzed', False) and RESULTS.joinpath('summary.json').exists():
        with open(RESULTS/'summary.json', 'r', encoding='utf-8') as f:
            summary = json.load(f)

        st.divider()
        st.header("Результаты диагностики")

        for idx, (case_name, case_data) in enumerate(summary['cases'].items()):

            with st.container():
                st.subheader(case_name)

                c1, c2, c3 = st.columns(3)  # st.columns(2) делит экран на три части
                c1.metric("Оценено минут", case_data['evaluated'])
                c2.metric("Минуты предупреждения", case_data['alarm_minutes'])

                lead_time = case_data['minutes_before_observed_collapse']
                c3.metric("До падения оборотов", f"{lead_time:g} мин" if lead_time is not None else "—")

                if case_data['episodes'] > 0:
                    first_alarm = escape(str(case_data['first_alarm']))
                    st.markdown(
                        f'<div class="case-status case-status--warning">'
                        f'<strong>Предупреждение</strong> · Первый сигнал {first_alarm}</div>',
                        unsafe_allow_html=True,
                    )
                else:
                    st.markdown(
                        '<div class="case-status">Предупреждение не сформировано</div>',
                        unsafe_allow_html=True,
                    )

                img_path = RESULTS/f'KS{idx+1}.png'
                if os.path.exists(str(img_path)):
                    st.image(str(img_path), use_column_width=True)
                else:
                    st.warning(f"График для {case_name} не найден.")

                st.divider() # разделяющая линия

with tab2:
    st.subheader("Загрузка пользовательских данных")
    uploaded_files = st.file_uploader("Выберите Excel-файлы с данными", type=["xlsx"], accept_multiple_files=True)

    if uploaded_files:
        st.success(f"Выбрано файлов: {len(uploaded_files)}")
        st.info("Положите файлы в корень проекта (рядом с `detect.py`) и используйте вкладку «Запуск».")

with tab3:
    st.header("Детали реализации и ограничения")

    st.subheader("Данные и признаки")
    st.markdown("""
    *   **Обучающая выборка:** пример нормальной штатной работы.
    *   **Аварийные записи:** КС-1 (05.01.2021), КС-2 (16.01.2022).
    *   **Подозрительные признаки:** VоГГ, Fc2, Fc4 (показали наибольший рост перед отказом).
    *   **Открытые вопросы:** Роль каналов Т638 и V1 остается неясной и требует физической интерпретации.
    """)

    st.subheader("Проблемы данных")
    st.write("В штатной записи есть пропуски, интервалы с постоянными значениями и всплески. Алгоритм отфильтровывает невалидные данные, чтобы избежать ложных предупреждений.")

    st.subheader("Сравнение чувствительности (2 vs 5 минут)")
    st.write("""
    Мы тестировали срабатывание по 2 минутам подряд.
    *Плюс:* КС-2 ловится лучше (сигнал за 17 минут до отказа).
    *Минус:* Число ложных эпизодов на отложенных нормальных данных вырастает с 15 до 38.
    Поэтому в базовой версии оставлено окно в 5 минут.
    """)

with st.sidebar:
    st.markdown("### Газпром")
    st.markdown("---")
    st.info("Прототип системы раннего предупреждения неисправности опорного подшипника ГТД.")
    with st.expander("Как работает алгоритм"):
        st.write("Объединяет вибрацию и гармоники в общий показатель. Предупреждение возникает после пяти последовательных минут выше порога.")
    st.caption("Разработка: Ранний Сигнал")
