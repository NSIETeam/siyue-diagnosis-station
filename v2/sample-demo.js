/* 示例诊断报告数据 —— 纯演示，与任何真实学生/记录无关。
   结构对齐 v2/report-roles.js 的 buildModel(record)：
     verdicts[]  逐题得分（n 题号 / verdict 判定 / full 满分 / got 得分 / avg 班均 / mod 模块）
     report.*    等级档位、名次班均、失分归因、三层面建议
   合计：100 分满分，得 76 分；6 道失分题共丢 24 分。 */
window.SIYUE_SAMPLE = {
  id: 'sample-report',
  title: '七年级数学 · 一元一次方程单元测',
  student_name: '林一鸣',
  school: '思跃培优 · 示例校区',
  subject: 'math',
  grade: '七年级',
  created_at: '2026-12-06',

  verdicts: [
    { n: 1,  verdict: 'right', full: 3,  got: 3,  avg: 2.8,  type: '选择', level: '易', mod: '有理数运算', topic: '有理数加减法则', reason: '' },
    { n: 2,  verdict: 'right', full: 3,  got: 3,  avg: 2.9,  type: '选择', level: '易', mod: '有理数运算', topic: '有理数乘除与符号', reason: '' },
    { n: 3,  verdict: 'right', full: 3,  got: 3,  avg: 2.7,  type: '填空', level: '易', mod: '有理数运算', topic: '科学记数法', reason: '' },
    { n: 4,  verdict: 'half',  full: 5,  got: 3,  avg: 3.6,  type: '填空', level: '中', mod: '有理数运算', topic: '数轴与绝对值的距离意义', reason: '会但不全' },

    { n: 5,  verdict: 'right', full: 3,  got: 3,  avg: 2.6,  type: '选择', level: '易', mod: '整式运算', topic: '合并同类项', reason: '' },
    { n: 6,  verdict: 'wrong', full: 4,  got: 2,  avg: 2.5,  type: '填空', level: '中', mod: '整式运算', topic: '去括号时的符号变化', reason: '会做做错' },
    { n: 7,  verdict: 'right', full: 5,  got: 5,  avg: 4.2,  type: '解答', level: '中', mod: '整式运算', topic: '整式化简求值', reason: '' },

    { n: 8,  verdict: 'right', full: 3,  got: 3,  avg: 2.8,  type: '选择', level: '易', mod: '一元一次方程', topic: '等式的基本性质', reason: '' },
    { n: 9,  verdict: 'right', full: 4,  got: 4,  avg: 3.5,  type: '填空', level: '易', mod: '一元一次方程', topic: '移项与合并', reason: '' },
    { n: 10, verdict: 'wrong', full: 5,  got: 3,  avg: 3.4,  type: '解答', level: '中', mod: '一元一次方程', topic: '去分母解方程', reason: '会做做错' },
    { n: 11, verdict: 'right', full: 4,  got: 4,  avg: 3.2,  type: '解答', level: '中', mod: '一元一次方程', topic: '方程解的意义与代入', reason: '' },

    { n: 12, verdict: 'half',  full: 8,  got: 4,  avg: 5.1,  type: '解答', level: '中', mod: '方程应用题', topic: '行程问题：相遇与追及', reason: '会但不全' },
    { n: 13, verdict: 'right', full: 8,  got: 8,  avg: 6.0,  type: '解答', level: '中', mod: '方程应用题', topic: '工程问题：工作效率', reason: '' },
    { n: 14, verdict: 'half',  full: 8,  got: 6,  avg: 5.2,  type: '解答', level: '难', mod: '方程应用题', topic: '销售问题：进价与利润', reason: '会但不全' },

    { n: 15, verdict: 'right', full: 5,  got: 5,  avg: 3.9,  type: '填空', level: '易', mod: '图形初步', topic: '角的和差与余补角', reason: '' },
    { n: 16, verdict: 'right', full: 5,  got: 5,  avg: 4.1,  type: '解答', level: '中', mod: '图形初步', topic: '线段中点与长度计算', reason: '' },

    { n: 17, verdict: 'half',  full: 24, got: 12, avg: 12.4, type: '解答', level: '难', mod: '压轴综合', topic: '方程与图形结合的动点问题', reason: '会但不全' }
  ],

  report: {
    meta: {
      name: '林一鸣',
      school: '思跃培优 · 示例校区',
      grade: '七年级',
      className: '七年级数学 · 示例班',
      exam: '2026 年 12 月 · 一元一次方程单元测（示例数据）',
      examShort: '一元一次方程单元测',
      date: '2026 年 12 月 6 日'
    },
    full: 100,
    classAvg: 70.9,
    classSize: 42,
    rank: 12,
    bands: [
      { name: 'A 基础班', min: 0,  max: 59 },
      { name: 'S 提高班', min: 60, max: 84 },
      { name: 'S+ 尖子班', min: 85, max: 100 }
    ],
    wrongs: [
      { n: 4, title: '数轴与绝对值的距离意义', mine: '答：-3 和 5', right: '答：-7 和 3',
        know: '数轴上两点距离＝两点坐标差的绝对值', levelDesc: '中等',
        errFlag: '会但不全', errText: '两类情况只写了一类，漏掉点在原点左侧的解，属于“情况没讨论全”。',
        steps: '先设该点坐标 x，再写 |x − (−2)| = 5，得 x + 2 = 5 或 x + 2 = −5。',
        tip: '看到“距离”先想绝对值，写出绝对值方程后永远拆成两解。',
        summary: '绝对值方程必拆两解，写完回头检查是否两类都在。' },

      { n: 6, title: '去括号时的符号变化', mine: '答：3a − 2b', right: '答：3a + 2b',
        know: '括号前是负号，去掉后括号内每一项都要变号', levelDesc: '中等',
        errFlag: '会做做错', errText: '只把第一项变了号，第二项漏变，属于典型的“符号只改一半”。',
        steps: '−(2b) 要变成 +2b，逐项变号后再合并同类项。',
        tip: '去括号时用笔把每一项单独划一下，改一项划一项，别整块跳。',
        summary: '负号去括号＝逐项变号，不能只改第一项。' },

      { n: 10, title: '去分母解方程', mine: '答：x = 3', right: '答：x = 2',
        know: '去分母时每一项都要乘最小公倍数，含常数项', levelDesc: '中等',
        errFlag: '会做做错', errText: '去分母时右边的常数项忘了乘公倍数，导致最后结果整体偏移。',
        steps: '两边同乘 6：3(x−1) − 2(x+1) = 6，再拆括号移项。',
        tip: '去分母后立刻回看“有没有哪一项没乘”，特别是单独的常数。',
        summary: '去分母是整式乘，不是只乘含 x 的项。' },

      { n: 12, title: '行程问题：相遇与追及', mine: '答：2 小时', right: '答：1.5 小时',
        know: '相遇看路程和，追及看路程差，单位要统一', levelDesc: '中等',
        errFlag: '会但不全', errText: '方程列对了，但把分钟换算成小时时错了一步，属于“式子对、单位错”。',
        steps: '先统一成小时，再写 40t + 60t = 150，解得 t = 1.5。',
        tip: '列式前先在草稿上标一遍单位，算完再检查结果是否合理。',
        summary: '行程题先统一单位，再决定用路程和还是路程差。' },

      { n: 14, title: '销售问题：进价与利润', mine: '答：盈利 60 元', right: '答：盈利 40 元',
        know: '利润＝售价 − 进价，打折是在标价上乘折扣', levelDesc: '较难',
        errFlag: '会但不全', errText: '把折扣乘在了进价上，混淆了“标价打折”和“成本加成”。',
        steps: '售价 = 标价 × 0.8，利润 = 售价 − 进价，两步分开算。',
        tip: '遇到“打折”先在题上圈出打折的对象，标价和进价分两行写。',
        summary: '折扣只作用于标价，别和进价混在一起。' },

      { n: 17, title: '方程与图形结合的动点问题', mine: '答：写出前两问，第三问未完成', right: '答：三问完整，t = 2 或 t = 6',
        know: '用含 t 的式子表示动点位置，再按图形条件列方程', levelDesc: '难',
        errFlag: '会但不全', errText: '前两问思路正确，第三问没有分情况讨论，只写了一个时间点。',
        steps: '设运动时间为 t，分段写出两点坐标，按“重合”与“相距”分别列方程。',
        tip: '压轴题先写“情况一/情况二”的框架，再逐个小问填，比一次想全更稳。',
        summary: '动点题按时间段分情况，先搭框架再算。' }
    ],
    advice: {
      goal: '把“会做却丢分”的 24 分收回来，先稳 S 档，再冲 S+。',
      dims: [
        { idx: '一', title: '知识模块与题型', sub: '按失分从多到少排序 · 先补缺口最大的', items: [
          { title: '先补「压轴综合」的分情况意识',
            desc: '压轴丢 12 分，不是不会，是只写了一种情况。先把“分情况讨论”练成固定动作。',
            act: '每周 2 道动点题，只练第一问的“分情况框架”，不追求算完。' },
          { title: '再补「方程应用题」的单位与对象',
            desc: '两道应用题都是列式正确、细节出错：一处单位换算，一处折扣对象。',
            act: '做题时强制在草稿上标注单位与“打折对象”，做完对口一遍。' }
        ] },
        { idx: '二', title: '学习习惯', sub: '审题 → 答题 → 复查，三步都要落成动作', items: [
          { title: '审题时圈条件',
            desc: '本次 6 道失分题里有 4 道不是不会，而是条件读漏或只读了一半。',
            act: '读题时用笔圈出“距离 / 折扣 / 相遇”，圈完再动笔。' }
        ] },
        { idx: '三', title: '方法', sub: '把易错点固化成检查清单', items: [
          { title: '建立三行检查清单',
            desc: '符号是否逐项变、去分母是否每项都乘、结果是否两解。',
            act: '每次交卷前按清单扫一遍，三行不超过 30 秒。' }
        ] }
      ]
    },
    practice: [],
    role: {
      parent: {
        verdict: '孩子的基础很稳，六道失分题里有四道是“会做但没做全”，把细节收一收，这次能到 90 分以上。',
        band: {
          now: '76 分落在 S 提高班（60–84）中段，距 S+ 线还差 9 分。',
          gap: '可回收 24 分（会做做错 4 分 + 会但不全 20 分），没有整题空白。',
          rec: '建议 S 提高班常规 + 压轴专项；暂不进 S+（分情况讨论还没成型）。'
        }
      },
      student: { note: '先做错题重做，再对答案。' },
      teacher: {
        verdict: '基础稳、细节漏：24 分失分全部可回收，压轴第三问缺分情况讨论。',
        band: { now: '76 分，S 档中段。', gap: '会做做错 4 分、会但不全 20 分。', rec: 'S + 压轴专项。' }
      }
    }
  }
};
