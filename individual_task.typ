// Индивидуальное задание на практику (отдельный документ).
//
// Повторяет форму из docs/Индивидуальное_задание_на_практику_профильная_организация1.docx
// Поля задаются в вызове practice(...) внизу файла.
//
// Сборка: typst compile individual_task.typ

#let vuz-header = align(center)[
  #set par(leading: 0.8em, spacing: 0.8em)
  #text(size: 11pt)[МИНИСТЕРСТВО НАУКИ И ВЫСШЕГО ОБРАЗОВАНИЯ РОССИЙСКОЙ ФЕДЕРАЦИИ] \
  #text(size: 10pt)[федеральное государственное бюджетное образовательное учреждение высшего образования] \
  #text(size: 13pt, weight: "bold")[«Вятский государственный университет»] \
  #text(size: 12pt)[(ВятГУ)]
]

#let serif = "Liberation Serif"
#let mono = "DejaVu Sans Mono"
#let blue = rgb("#0000ff")
#let red = rgb("#c00000")
#let red-line = 1.25cm

// Подпись таблицы: «Таблица N — ...» над таблицей.
#let tabcap(number, body) = block(
  above: 0.9em,
  below: 0.35em,
  width: 100%,
  sticky: true,
)[
  #set text(size: 12pt)
  *Таблица #number* --- #body
]

#let heading-typography(it) = block(
  above: 1.5em,
  below: 1em,
  sticky: true,
)[
  #set text(weight: "bold", size: 14pt)
  #pad(left: red-line, it)
]

#let figure-caption(it) = block(
  above: 0.3em,
  below: 0.9em,
  width: 100%,
  sticky: true,
)[
  #v(0.35em)
  #set text(size: 12pt)
  #set par(first-line-indent: 0pt)
  #align(center)[*Рисунок #counter(figure).get().first()* --- #it.body]
]

// Поле подписи: значение над линией, пояснение под ней.
#let sigcell(label, value: none) = block(height: 15.7mm, width: 100%)[
  #if value != none {
    place(top + center, dy: 5.0mm, text(size: 11pt, value))
  }
  #place(top + left, dy: 9.2mm, line(length: 100%, stroke: 0.5pt))
  #place(top + center, dy: 9.55mm, text(size: 10pt, label))
]

// Форма индивидуального задания на практику.
#let practice(
  student: "Фамилия Имя Отчество",
  institute: "ФАВТ",
  specialty: "09.03.01, Информатика и вычислительная техника",
  profile: "Программное и аппаратное обеспечение вычислительной техники",
  kind: "Производственная",
  date-start: "—",
  date-end: "—",
  place: "—",
  tasks: (),
  supervisor-org: "—",
  supervisor-univ: "—",
  body: [],
) = {
  page(
    paper: "a4",
    margin: (left: 20mm, right: 10mm, top: 10mm, bottom: 8mm),
    numbering: none,
    header: none,
    footer: none,
  )[
    #set text(font: serif, size: 12pt, lang: "ru", hyphenate: false)
    #set par(first-line-indent: 0pt, justify: false, leading: 0.5em, spacing: 0.55em)

    #pad(left: 125mm)[
      Приложение №3 \
      к приказу ВятГУ \
      от#h(35mm)№
    ]

    #v(3.4mm)
    #align(center)[
      *Форма индивидуального задания для обучающегося, направленного на практику* \
      *в профильную организацию*
    ]

    #v(2.2mm)
    #vuz-header

    #v(1.65mm)
    #align(center)[ИНДИВИДУАЛЬНОЕ ЗАДАНИЕ НА ПРАКТИКУ]
    #let flabel(label) = table.cell(
      inset: (left: 1.9mm, top: 0.4mm, bottom: 0.2mm),
    )[#box(width: 62mm)[#label]]
    #let fval(value, ins: 2mm) = table.cell(
      inset: (left: ins, top: 0.2mm, bottom: 0.4mm),
      stroke: (bottom: 0.5pt),
      align: left + horizon,
    )[#value]

    #table(
      columns: (54.3mm, 1fr),
      stroke: none,
      inset: 0pt,
      rows: (5.82mm, 5.82mm, 9.91mm, 5.82mm, 5.82mm, 5.82mm, 9.91mm),
      flabel[Ф.И.О. обучающегося],
      fval[#student],
      flabel[Институт/факультет],
      fval[#institute],
      table.cell(inset: (left: 1.9mm, top: 0.4mm))[
        #box(width: 62mm)[Направление подготовки \ (специальность)]
      ],
      fval[#specialty],
      flabel[Направленность (профиль)],
      fval[#profile],
      flabel[Вид практики],
      fval[#kind],
      flabel[Сроки прохождения практики с],
      fval(ins: 19.4mm)[#date-start#h(14mm)по#h(25mm)#date-end],
      table.cell(inset: (left: 1.9mm, bottom: 0.7mm), align: left + bottom)[
        #box(width: 62mm)[Место прохождения практики]
      ],
      table.cell(
        inset: (left: 9.1mm, bottom: 0.5mm),
        stroke: (bottom: 0.5pt),
        align: left + bottom,
      )[#place],
    )

    #v(-2.5mm)
    #pad(left: 40mm)[
      #align(center, text(size: 9pt)[
        (наименование организации, структурного подразделения организации)
      ])
    ]

    #v(5.0mm)

    // --- таблица заданий ---------------------------------------------------
    #let task-cells = tasks.map(t => (
      table.cell(align: center + horizon, inset: (x: 1mm, y: 0.6mm))[#text(size: 12pt)[#t.at(0)]],
      table.cell(align: left + horizon, inset: (x: 1.5mm, y: 0.8mm))[
        #set par(leading: 0.55em, spacing: 0.55em)
        #text(size: 11pt)[#t.at(1)]
      ],
      table.cell(align: center + horizon, inset: (x: 1mm, y: 0.6mm))[#text(size: 12pt)[#t.at(2)]],
    )).flatten()

    #table(
      columns: (15.1mm, 1fr, 24.4mm),
      rows: (24.3mm,) + tasks.map(_ => auto),
      stroke: 0.5pt,
      inset: (x: 1mm, y: 0.6mm),
      align: center + horizon,
      table.cell[Номер \ п/п],
      table.cell[Перечень заданий, которые подлежат выполнению в ходе практики],
      table.cell[Сроки \ выполнения],
      ..task-cells,
    )

    // --- ознакомление ------------------------------------------------------
    #v(3.0mm)
    #grid(
      columns: (1fr, 92.5mm),
      column-gutter: 0mm,
      align: left + top,
      [С индивидуальным заданием ознакомлен(а)],
      [
        #v(4.4mm)
        #line(length: 100%, stroke: 0.5pt)
        #v(-1.9mm)
        #align(center, text(size: 9pt)[(дата, подпись обучающегося)])
      ],
    )

    #v(2.3mm)
    #pad(right: 2.5mm)[
      Индивидуальное задание на практику разработано в соответствии с рабочей
      программой практики.
    ]

    #v(6.7mm)
    Руководитель практики от профильной \
    #v(1.3mm)
    #grid(
      columns: (auto, 32.5mm, auto, 1fr),
      column-gutter: 2.8mm,
      align: (left + bottom, left + bottom, left + bottom, left + bottom),
      [организации назначен приказом (распоряжением) №],
      line(length: 100%, stroke: 0.5pt),
      [от],
      line(length: 100%, stroke: 0.5pt),
    )
    #pad(left: 98mm)[
      #align(center, text(size: 9pt)[
        (номер и дата распорядительного акта профильной \
        организации)
      ])
    ]

    #v(0.6mm)
    Индивидуальное задание, выполняемое обучающимся в период практики, согласую.

    // --- подписи руководителей --------------------------------------------
    #v(2.2mm)
    #let role-cell(role) = table.cell(align: left + top, inset: 0pt)[
      #set par(leading: 0.5em, spacing: 0.5em)
      #role
    ]
    #table(
      columns: (48mm, 28.6mm, 4.9mm, 27.2mm, 12.8mm, 54.1mm),
      rows: (15.7mm, 15.7mm),
      stroke: none,
      inset: 0pt,
      role-cell[Руководитель практики от \ профильной организации],
      table.cell(inset: 0pt)[#sigcell([(дата)])],
      table.cell[],
      table.cell(inset: 0pt)[#sigcell([(подпись)])],
      table.cell[],
      table.cell(inset: 0pt)[#sigcell([(Ф.И.О.)], value: supervisor-org)],
      role-cell[Руководитель \ практики от университета],
      table.cell(inset: 0pt)[#sigcell([(дата)])],
      table.cell[],
      table.cell(inset: 0pt)[#sigcell([(подпись)])],
      table.cell[],
      table.cell(inset: 0pt)[#sigcell([(Ф.И.О.)], value: supervisor-univ)],
    )
  ]
}

#practice(
  student: "Черкасов Александр Андреевич",
  institute: "ФАВТ",
  specialty: "09.03.01, Информатика и вычислительная техника",
  profile: "Программное и аппаратное обеспечение вычислительной техники",
  kind: "Производственная",
  date-start: "__.__.2026",
  date-end: "__.__.2026",
  place: "КОГБУ «ЦСРИРИСУ»",
  tasks: (
    (
      "1.",
      "Пройти инструктаж по ознакомлению с правилами внутреннего трудового распорядка, охраны труда, техники безопасности, противопожарной безопасности, санитарно-эпидемиологическими правилами и гигиеническими нормативами, а также вводный инструктаж и инструктаж на рабочем месте",
      "__.__.2026",
    ),
    (
      "2.",
      "Разработать сервис расписания ВятГУ TimeSyncBot: парсер официальных отчётов, REST API, Telegram-бота и Android-приложение с офлайн-режимом, виджетом и уведомлениями.",
      "__.__.2026",
    ),
  ),
  supervisor-org: "Мельков А.К.",
  supervisor-univ: "Тарасов В.Л.",
)
