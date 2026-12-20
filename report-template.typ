// Локальный шаблон отчёта по практике (Typst 0.13+).
//
// Титульный лист повторяет форму из
// docs/6_Форма_Титульный_лист_отчета_по_практике_2026.docx:
// логотип, «ОТЧЕТ ПО ___ ПРАКТИКЕ», поля обучающегося и подписи руководителей.
//
// Использование:
//   #import "report-template.typ": lab, tabcap
//   #show: lab.with(
//     student: "Фамилия И. О.",
//     direction: "09.03.01, Информатика и вычислительная техника",
//     place: "Название организации",
//     year: "2026",
//   )
//   = Введение
//   ...
//   #tabcap(1, [Название таблицы])

#let serif = "Liberation Serif"
#let mono = "DejaVu Sans Mono"
#let blue = rgb("#0000ff")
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

// Титульный лист отчёта по практике + основной текст.
#let vuz-header = align(center)[
  #set par(leading: 0.8em, spacing: 0.8em)
  #text(size: 11pt)[МИНИСТЕРСТВО НАУКИ И ВЫСШЕГО ОБРАЗОВАНИЯ РОССИЙСКОЙ ФЕДЕРАЦИИ] \
  #text(size: 10pt)[федеральное государственное бюджетное образовательное учреждение высшего образования] \
  #text(size: 13pt, weight: "bold")[«Вятский государственный университет»] \
  #text(size: 12pt)[(ВятГУ)]
]

#let lab(
  student: "Фамилия И. О.",
  direction: "09.03.01, Информатика и вычислительная техника",
  place: "Наименование организации",
  year: "2026",
  supervisor-univ: "",
  body,
) = {
  // --- титульный лист -------------------------------------------------------
  page(
    paper: "a4",
    margin: (left: 30mm, right: 12.5mm, top: 20mm, bottom: 20mm),
    numbering: none,
    header: none,
    footer: none,
  )[
    #set text(font: serif, size: 12pt, lang: "ru", hyphenate: false)
    #set par(first-line-indent: 0pt, justify: false, leading: 0.75em, spacing: 0.75em)

    #vuz-header

    #v(26.9mm)
    #align(center)[
      #set text(size: 14pt, weight: "bold")
      #set par(leading: 0.5em, spacing: 0.5em)
      ОТЧЕТ \
      #table(
        columns: (auto, 74mm, auto),
        stroke: none,
        inset: (x: 0mm, y: 0pt),
        align: horizon,
        [ПО],
        table.cell(stroke: (bottom: 0.5pt), inset: (bottom: 1.1mm))[#box(height: 3mm)],
        [ПРАКТИКЕ],
      )
    ]

    #v(36.65mm)

    // Поля обучающегося: таблица без вертикальных линий, линии — нижние границы ячеек.
    #let caption(t) = text(size: 9pt, style: "italic")[#t]
    #let line-bottom = (bottom: 0.5pt)

    #table(
      columns: (59.25mm, 1fr),
      stroke: none,
      inset: 0pt,
      rows: (5.57mm, 5.57mm, 5.57mm, 5.57mm, 4.99mm, 5.57mm, 4.21mm, 6.37mm, 6.37mm),
      table.cell(colspan: 2, stroke: line-bottom, align: center + horizon)[#student],
      table.cell(colspan: 2, align: center + top, inset: (top: 0.2mm))[#caption[(Ф.И.О. обучающегося)]],
      table.cell(colspan: 2, stroke: line-bottom, align: center + horizon)[#direction],
      table.cell(colspan: 2, align: center + top, inset: (top: 0.2mm))[
        #caption[(направление подготовки (специальность), направленность (профиль))]
      ],
      table.cell(colspan: 2)[],
      table.cell(align: left + horizon, inset: (left: 1.9mm))[Место прохождения практики],
      table.cell(stroke: line-bottom, align: left + horizon, inset: (left: 1.9mm))[#place],
      table.cell[],
      table.cell(align: center + top, inset: (top: 0.2mm))[
        #caption[(наименование организации, структурного подразделения организации)]
      ],
      table.cell(colspan: 2, stroke: line-bottom)[],
      table.cell(colspan: 2, align: center + top, inset: (top: 0.2mm))[
        #caption[(наименование организации, структурного подразделения организации)]
      ],
    )

    #v(19.9mm)

    // Итоговая оценка и подписи руководителей.
    #table(
      columns: (52.51mm, 28.59mm, 4.90mm, 27.18mm, 9.33mm, 44.40mm),
      stroke: none,
      inset: 0pt,
      rows: (6.54mm, 12.15mm, 5.04mm, 9.88mm, 5.04mm),
      // Итоговая оценка
      table.cell(align: left + horizon, inset: (left: 1.9mm))[Итоговая оценка:],
      table.cell(colspan: 5, stroke: line-bottom)[],
      // Руководитель практики от университета
      table.cell(align: left + top, inset: (left: 1.9mm, top: 2.3mm))[
        Руководитель \
        практики от университета
      ],
      table.cell(stroke: line-bottom)[],
      table.cell[],
      table.cell(stroke: line-bottom)[],
      table.cell[],
      table.cell(stroke: line-bottom, align: center + bottom, inset: (bottom: 0.4mm))[
        #if supervisor-univ != "" {
          text(size: 11pt, supervisor-univ)
        }
      ],
      // Подписи под линиями
      table.cell[],
      table.cell(align: center + top, inset: (top: 0.1mm))[#caption[(дата)]],
      table.cell[],
      table.cell(align: center + top, inset: (top: 0.1mm))[#caption[(подпись)]],
      table.cell[],
      table.cell(align: center + top, inset: (top: 0.1mm))[#caption[(Ф.И.О.)]],
      // Руководитель практики от организации
      table.cell(align: left + top, inset: (left: 1.9mm, top: 0.2mm))[
        Руководитель \
        практики от организации
      ],
      table.cell(stroke: (top: 0.5pt))[],
      table.cell[],
      table.cell(stroke: (top: 0.5pt))[],
      table.cell[],
      table.cell(stroke: (top: 0.5pt))[],
      // Подписи
      table.cell[],
      table.cell(stroke: (top: 0.5pt), align: center + top, inset: (top: 0.1mm))[#caption[(дата)]],
      table.cell[],
      table.cell(stroke: (top: 0.5pt), align: center + top, inset: (top: 0.1mm))[#caption[(подпись)]],
      table.cell[],
      table.cell(stroke: (top: 0.5pt), align: center + top, inset: (top: 0.1mm))[#caption[(Ф.И.О.)]],
    )

    #v(1fr)
    #align(center, text(size: 12pt)[Киров, #year г.])
    #v(2.5mm)
  ]

  // --- основной текст --------------------------------------------------------
  set page(
    paper: "a4",
    margin: (top: 20mm, bottom: 20mm, left: 30mm, right: 15mm),
    numbering: "1",
    number-align: center,
  )
  set text(font: serif, size: 14pt, lang: "ru")
  set par(
    first-line-indent: (amount: red-line, all: true),
    justify: true,
    spacing: 0.85em,
    leading: 0.85em,
  )
  show heading.where(level: 1): heading-typography
  show heading.where(level: 2): heading-typography
  show heading.where(level: 3): heading-typography
  show figure.caption: figure-caption
  show raw: set text(font: mono, size: 10pt)
  show raw.where(block: true): it => block(
    width: 100%,
    fill: luma(245),
    inset: 8pt,
    radius: 3pt,
    above: 0.7em,
    below: 0.7em,
    it,
  )
  show link: set text(fill: blue)
  set list(indent: red-line, marker: [--], spacing: 0.85em, body-indent: 0.6em)
  set enum(indent: red-line, numbering: "1.", spacing: 0.85em, body-indent: 0.6em)
  show math.equation.where(block: true): set block(above: 0.9em, below: 0.9em)
  set table(
    stroke: 0.4pt + luma(120),
    inset: 5pt,
    align: center + horizon,
  )
  body
}
