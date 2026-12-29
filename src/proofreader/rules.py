"""离线规则引擎：常见错别字词表 + 搭配/标点/病句模式。

设计原则：宁缺毋滥。规则只收录把握较大的错误，拿不准的语境问题
交给大模型引擎（llm.py）或 MacBERT（pycorrector_engine.py）判断。
词表为人工整理，借鉴了 pycorrector 等开源项目「词表+语言模型」
分工的思路，但条目与代码均为独立编写。
"""
from __future__ import annotations

import re
from calendar import monthrange

from .models import (SEV_HIGH, SEV_LOW, SEV_MEDIUM, TYPE_FORMAT, TYPE_GRAMMAR,
                     TYPE_PUNCT, TYPE_TYPO, TYPE_WORDING, Issue, Paragraph)

# ---------------------------------------------------------------- 错别字词表
# 格式：错误写法>正确写法，每行一条。只收录无歧义的常见错误。
_WRONG_WORDS = """
按装>安装
帐号>账号
帐户>账户
台帐>台账
账篷>帐篷
家俱>家具
侯车>候车
侯选>候选
等侯>等候
侍侯>侍候
以经>已经
既使>即使
即然>既然
必竟>毕竟
毕竞>毕竟
尤如>犹如
尤豫>犹豫
决对>绝对
做为>作为
工做>工作
做业>作业
创做>创作
制做>制作
操做>操作
印像>印象
现像>现象
形像>形象
抽像>抽象
对像>对象
气像>气象
景像>景象
需知>须知
须要>需要
历害>厉害
厉史>历史
经厉>经历
付合>符合
付加>附加
副出>付出
穿带>穿戴
佩带>佩戴
锻练>锻炼
提练>提炼
寻人启示>寻人启事
反应情况>反映情况
反应问题>反映问题
反应意见>反映意见
严俊>严峻
统畴>统筹
部暑>部署
部置>布置
安祥>安详
吉详>吉祥
详和>祥和
端祥>端详
暴光>曝光
爆光>曝光
辩别>辨别
辩认>辨认
辨论>辩论
急燥>急躁
暴燥>暴躁
烦燥>烦躁
侧隐之心>恻隐之心
松驰>松弛
张驰>张弛
戮穿>戳穿
杀戳>杀戮
搭挡>搭档
挡案>档案
恶耗>噩耗
恶梦>噩梦
费除>废除
宣染>渲染
喧扬>宣扬
合协>和谐
晖煌>辉煌
娇傲>骄傲
决别>诀别
堪误>勘误
厉志>励志
激厉>激励
临摩>临摹
冒然>贸然
模胡>模糊
摹仿>模仿
迁徒>迁徙
亲睐>青睐
倾泄>倾泻
渲泄>宣泄
溶合>融合
善长>擅长
妊辰>妊娠
剩于>剩余
事在必行>势在必行
舒发>抒发
挑畔>挑衅
停舶>停泊
妥贴>妥帖
歪门斜道>歪门邪道
暇疵>瑕疵
陷井>陷阱
峻工>竣工
雁品>赝品
涌护>拥护
涌挤>拥挤
鱼具>渔具
脏款>赃款
震憾>震撼
振惊>震惊
震奋>振奋
支拄>支柱
姿意>恣意
座落>坐落
坐阵>坐镇
坐位>座位
尊守>遵守
尊循>遵循
阻饶>阻挠
防碍>妨碍
针贬>针砭
凑和>凑合
幅射>辐射
毗临>毗邻
寒喧>寒暄
凭添>平添
沉缅>沉湎
决窍>诀窍
精萃>精粹
喝采>喝彩
主弦律>主旋律
洁白无暇>洁白无瑕
其它>其他
必须品>必需品
爆发户>暴发户
变换莫测>变幻莫测
不齿下问>不耻下问
不寒而粟>不寒而栗
不可思异>不可思议
不醒人事>不省人事
不言而谕>不言而喻
才华横益>才华横溢
沧海一栗>沧海一粟
查言观色>察言观色
产除>铲除
超群绝仑>超群绝伦
撑目结舌>瞠目结舌
惩前避后>惩前毖后
持之以衡>持之以恒
冲锋陷陈>冲锋陷阵
出类拔粹>出类拔萃
穿流不息>川流不息
垂诞三尺>垂涎三尺
唇枪舌箭>唇枪舌剑
从容不坡>从容不迫
大才小用>大材小用
大名顶顶>大名鼎鼎
大廷广众>大庭广众
当仁不浪>当仁不让
道貌安然>道貌岸然
得不尝失>得不偿失
得天独后>得天独厚
调以轻心>掉以轻心
独挡一面>独当一面
渡日如年>度日如年
对证下药>对症下药
耳儒目染>耳濡目染
繁文褥节>繁文缛节
防微杜见>防微杜渐
飞扬拔扈>飞扬跋扈
凤毛鳞角>凤毛麟角
俯首贴耳>俯首帖耳
甘之如怡>甘之如饴
革革不入>格格不入
功亏一溃>功亏一篑
孤注一郑>孤注一掷
冠冕堂黄>冠冕堂皇
海市唇楼>海市蜃楼
含辛如苦>含辛茹苦
汗流夹背>汗流浃背
好高鹜远>好高骛远
和霭可亲>和蔼可亲
轰轰列列>轰轰烈烈
虎视耽耽>虎视眈眈
画龙点晴>画龙点睛
挥霍无渡>挥霍无度
浑浑恶恶>浑浑噩噩
积劳成急>积劳成疾
记忆尤新>记忆犹新
骄生惯养>娇生惯养
接种而至>接踵而至
金壁辉煌>金碧辉煌
精兵减政>精兵简政
精神抖数>精神抖擞
鞠躬尽粹>鞠躬尽瘁
倔犟>倔强
开源截流>开源节流
慷慨激扬>慷慨激昂
苦心孤旨>苦心孤诣
夸夸奇谈>夸夸其谈
脍灸人口>脍炙人口
滥芋充数>滥竽充数
厉精图治>励精图治
两全齐美>两全其美
廖廖无几>寥寥无几
另僻蹊径>另辟蹊径
洛绎不绝>络绎不绝
麻木不人>麻木不仁
慢不经心>漫不经心
毛骨耸然>毛骨悚然
貌和神离>貌合神离
美仑美奂>美轮美奂
门廷若市>门庭若市
迷天大谎>弥天大谎
明查秋毫>明察秋毫
名列前矛>名列前茅
摩肩接种>摩肩接踵
莫不关心>漠不关心
目不瑕接>目不暇接
难以至信>难以置信
旁证博引>旁征博引
蓬壁生辉>蓬荜生辉
披星带月>披星戴月
迫不急待>迫不及待
前扑后继>前仆后继
黔驴计穷>黔驴技穷
情不自尽>情不自禁
穷兵读武>穷兵黩武
趋之若骛>趋之若鹜
全力以付>全力以赴
人才倍出>人才辈出
融汇贯通>融会贯通
如火如茶>如火如荼
弱不经风>弱不禁风
杀一警百>杀一儆百
珊珊来迟>姗姗来迟
神采亦亦>神采奕奕
生灵涂碳>生灵涂炭
拾金不味>拾金不昧
试目以待>拭目以待
手屈一指>首屈一指
束手无册>束手无策
随声附合>随声附和
谈笑风声>谈笑风生
提纲契领>提纲挈领
天翻地复>天翻地覆
挺而走险>铤而走险
同仇敌慨>同仇敌忾
推心至腹>推心置腹
完壁归赵>完璧归赵
万事具备>万事俱备
妄自非薄>妄自菲薄
望尘莫急>望尘莫及
为虎作帐>为虎作伥
唯妙唯肖>惟妙惟肖
委屈求全>委曲求全
无动于中>无动于衷
无精打彩>无精打采
无可非异>无可非议
五彩宾纷>五彩缤纷
喜出忘外>喜出望外
相形见拙>相形见绌
心弛神往>心驰神往
心旷神宜>心旷神怡
信口开合>信口开河
兴高彩烈>兴高采烈
修养生息>休养生息
虚无飘渺>虚无缥缈
宣宾夺主>喧宾夺主
悬梁刺骨>悬梁刺股
寻序渐进>循序渐进
掩旗息鼓>偃旗息鼓
杨长避短>扬长避短
摇摇欲堕>摇摇欲坠
一愁莫展>一筹莫展
一凡风顺>一帆风顺
一股作气>一鼓作气
一气喝成>一气呵成
一如继往>一如既往
一丝不荀>一丝不苟
一蹋糊涂>一塌糊涂
一诺千斤>一诺千金
遗笑大方>贻笑大方
以逸代劳>以逸待劳
义气风发>意气风发
义气用事>意气用事
应接不瑕>应接不暇
忧柔寡断>优柔寡断
悠然而生>油然而生
有持无恐>有恃无恐
与日具增>与日俱增
欲盖弥章>欲盖弥彰
再接再励>再接再厉
责无旁代>责无旁贷
张灯结采>张灯结彩
张惶失措>张皇失措
仗义直言>仗义执言
真知卓见>真知灼见
震聋发聩>振聋发聩
执迷不误>执迷不悟
直接了当>直截了当
置若妄闻>置若罔闻
中流底柱>中流砥柱
众口烁金>众口铄金
众目癸癸>众目睽睽
重蹈复辙>重蹈覆辙
珠联壁合>珠联璧合
捉襟见时>捉襟见肘
自抱自弃>自暴自弃
自出机枢>自出机杼
纵横捭合>纵横捭阖
走头无路>走投无路
甘败下风>甘拜下风
言简意该>言简意赅
按步就班>按部就班
世外桃园>世外桃源
渡假>度假
不径而走>不胫而走
莫明其妙>莫名其妙
额首称庆>额手称庆
默守成规>墨守成规
既往不究>既往不咎
病入膏盲>病入膏肓
暗然失色>黯然失色
娇揉造作>矫揉造作
草管人命>草菅人命
凭心而论>平心而论
如法泡制>如法炮制
蜂涌而至>蜂拥而至
沤心沥血>呕心沥血
哀声叹气>唉声叹气
出奇不意>出其不意
浮想连篇>浮想联翩
饮鸠止渴>饮鸩止渴
不落巢臼>不落窠臼
金榜提名>金榜题名
惹事生非>惹是生非
伶牙利齿>伶牙俐齿
座享其成>坐享其成
绿草如荫>绿草如茵
"""

WRONG_WORDS: dict[str, str] = {}
for _line in _WRONG_WORDS.strip().splitlines():
    _wrong, _right = _line.split(">")
    if _wrong != _right:      # 跳过自映射的占位行
        WRONG_WORDS[_wrong] = _right


def parse_custom_dict(text: str) -> dict[str, str]:
    """解析用户自定义词表，每行「错误=正确」或「错误>正确」。"""
    result = {}
    for line in (text or "").splitlines():
        line = line.strip()
        if not line or line.startswith("#"):
            continue
        for sep in ("=", ">", "→", "\t"):
            if sep in line:
                wrong, right = [s.strip() for s in line.split(sep, 1)]
                if wrong and right and wrong != right:
                    result[wrong] = right
                break
    return result


# ---------------------------------------------------------------- 模式规则
# (正则, 替换模板, 类型, 严重程度, 理由)；替换模板为空表示仅提示。
_ADVERBS = ("认真|仔细|努力|积极|主动|自觉|严格|深入|全面|大力|不断|逐步|"
            "慢慢|轻轻|静静|默默|悄悄|渐渐|逐渐|稳步|扎实|切实|高度|充分|"
            "广泛|迅速|及时|果断|坚决|勇敢|热情|耐心|细心|专心|刻苦|勤奋")
_VERBS = ("学习|工作|检查|落实|推进|开展|完成|处理|研究|分析|总结|执行|"
          "组织|给予|抓好|做好|抓|管|走|说|听|看|做|想|干|办|学|练|读|写")
_ADJS = ("快|慢|好|顺利|出色|仔细|认真|清楚|明白|及时|到位|彻底|扎实|"
         "漂亮|精彩|热闹|开心|高兴|流利|熟练|准确|规范|完善|充分")
_ACTION_VERBS = ("跑|走|说|做|写|看|听|学|干|办|处理|完成|进行|落实|推进|"
                 "开展|执行|检查|管理|组织|安排|准备|介绍|讲解|汇报|"
                 "提高|提升|进步|发展|增长|下降|变化|改善|恢复|运行|运转")

_PATTERNS: list[tuple[str, str, str, str, str]] = [
    # 的 / 地 / 得
    (rf"({_ADVERBS})的({_VERBS})"
     r"(?!(?:习|作|究|查|织|理|排|备|绍|解|报|行|展|化|复|转)?"
     r"(?:态度|成果|报告|能力|精神|作风|意识|习惯|方法|方式|经验|"
     r"水平|质量|效率|情况|问题|任务|成绩|效果|过程|内容|重点|工作|"
     r"基础|总结|汇报|研判|记录|标准|表现|活动|计划|方案|安排|部署|"
     r"要求|规定|制度|机制|体系|环境|氛围|局面|形势|状态|环节|领域|"
     r"方面|事项|项目|工程|业务|服务|管理|实践|探索|创新|改革|发展))",
     r"\1地\2", TYPE_TYPO, SEV_MEDIUM,
     "状语修饰动词应用「地」，不用「的」。"),
    (rf"({_ACTION_VERBS})的({_ADJS})", r"\1得\2", TYPE_TYPO, SEV_MEDIUM,
     "动词后接补语应用「得」，不用「的」。"),
    (rf"({_ACTION_VERBS})的(很|非常|十分|特别|比较|相当)({_ADJS})",
     r"\1得\2\3", TYPE_TYPO, SEV_MEDIUM, "动词后接补语应用「得」，不用「的」。"),
    (rf"({_ACTION_VERBS})地({_ADJS})", r"\1得\2", TYPE_TYPO, SEV_MEDIUM,
     "动词后接补语应用「得」，不用「地」。"),
    (rf"({_ACTION_VERBS})地(很|非常|十分|特别|比较|相当)({_ADJS})",
     r"\1得\2\3", TYPE_TYPO, SEV_MEDIUM,
     "动词后接补语应用「得」，不用「地」。"),
    (r"(美丽|漂亮|重要|主要|关键|基本|根本|具体|实际|有效|良好|优秀|先进|"
     r"科学|合理|规范|完善|健全|强大|雄厚|丰富|宝贵|珍贵)地"
     r"(风景|问题|任务|工作|措施|办法|经验|资源|基础|条件|环境|氛围|局面)",
     r"\1的\2", TYPE_TYPO, SEV_MEDIUM, "定语修饰名词应用「的」，不用「地」。"),
    (rf"(我|你|他|她|我们|你们|他们|她们)地({_VERBS})", r"\1\2",
     TYPE_GRAMMAR, SEV_MEDIUM, "主语后不应加「地」，此处多字。"),
    # 在 / 再、登录、截至
    (r"再(家|学校|公司|单位|办公室|现场|会上|这里|那里|外面|里面|国内|国外)",
     r"在\1", TYPE_TYPO, SEV_MEDIUM, "表示处所应用「在」，不用「再」。"),
    (r"在(来一次|去一趟|说一遍|想一想|看一遍|检查一遍|核对一遍)",
     r"再\1", TYPE_TYPO, SEV_MEDIUM, "表示重复应用「再」，不用「在」。"),
    (r"登陆(网站|系统|平台|账号|账户|邮箱|后台|页面)", r"登录\1",
     TYPE_TYPO, SEV_MEDIUM, "进入系统/账号应用「登录」；「登陆」指登上陆地。"),
    (r"截止到(\d|今|目|本|去|上)", r"截至\1", TYPE_WORDING, SEV_LOW,
     "「截至」后接时间点；「截止」是不及物动词，后面不直接跟时间。"),
    (r"截止(目前|现在|今日|今天)", r"截至\1", TYPE_WORDING, SEV_LOW,
     "「截至」后接时间点；「截止」是不及物动词。"),
    # 必须 / 必需、反映 / 反应、暴发 / 爆发
    (r"必需(参加|完成|做到|遵守|坚持|严格|认真)", r"必须\1",
     TYPE_TYPO, SEV_MEDIUM, "表示一定要做应用「必须」；「必需」指必不可少之物。"),
    (r"反应(情况|问题|意见|诉求|呼声)", r"反映\1", TYPE_TYPO, SEV_MEDIUM,
     "把情况告诉上级/有关部门应用「反映」；「反应」指受刺激后的回应。"),
    (r"反映(灵敏|迟钝)", r"反应\1", TYPE_TYPO, SEV_MEDIUM,
     "此处指回应状态，应用「反应」。"),
    (r"暴发(战争|危机|冲突|革命|起义)", r"爆发\1",
     TYPE_TYPO, SEV_MEDIUM, "突然发生应用「爆发」；「暴发」多指洪水、山洪突然发作或突然发财。"),
    # 冗余 / 否定误用 / 疑问重复
    (r"涉及到", r"涉及", TYPE_WORDING, SEV_LOW,
     "「涉及」本身已含「到」意，「涉及到」为常见冗余，建议删去「到」。"),
    (r"(大约|大概)([^，。；！？]{1,14})左右", r"\1\2", TYPE_WORDING, SEV_MEDIUM,
     "「大约/大概」与「左右」语义重复，保留其一即可。"),
    (r"至少([^，。；！？]{1,12})以上", r"至少\1", TYPE_WORDING, SEV_MEDIUM,
     "「至少」与「以上」语义重复，保留其一即可。"),
    (r"最多([^，。；！？]{1,12})以下", r"最多\1", TYPE_WORDING, SEV_MEDIUM,
     "「最多」与「以下」语义重复，保留其一即可。"),
    (r"超过(\d[^，。；！？]{0,10})多", r"超过\1", TYPE_WORDING, SEV_LOW,
     "「超过」与「多」语义重复，保留其一即可。"),
    (r"原因是([^。；！？]{1,40})造成的", r"原因是\1", TYPE_GRAMMAR, SEV_MEDIUM,
     "「原因是……造成的」句式杂糅，删去「造成的」。"),
    (r"原因是由于", r"原因是", TYPE_GRAMMAR, SEV_MEDIUM,
     "「原因是由于」句式杂糅，保留「原因是」或「是由于」其一。"),
    (r"因为([^，。；！？]{1,24})的原因", r"因为\1", TYPE_WORDING, SEV_LOW,
     "「因为……的原因」语义重复，建议删去「的原因」。"),
    (r"目的为了", r"目的是", TYPE_GRAMMAR, SEV_MEDIUM,
     "「目的为了」搭配不当，应为「目的是」或「为了」。"),
    (r"旨在为了", r"旨在", TYPE_GRAMMAR, SEV_MEDIUM,
     "「旨在」已含目的意，后面不再加「为了」。"),
    (r"(防止|避免)([^。；！？]{0,16})不再(\w{1,6})", r"\1\2再\3",
     TYPE_GRAMMAR, SEV_HIGH,
     "「防止/避免」后误用否定，与原意相反，应删去「不」。"),
    (r"(是否|能否|可否)([^。？！；]{1,36})吗", r"\1\2", TYPE_GRAMMAR, SEV_MEDIUM,
     "「是否/能否」已表疑问，句末不再加「吗」。"),
    # 动宾搭配不当
    (r"(增加)([^，。；！？、]{0,8})(水平)"
     r"(?!监测|抽检|检测|评估|考核|检查|监督|管理|测试|调查)", r"提高\2\3",
     TYPE_WORDING, SEV_MEDIUM, "「水平」通常与「提高」搭配，不用「增加」。"),
    (r"(增加)([^，。；！？、]{0,8})(质量)"
     r"(?!管理|监督|控制|检测|体系|标准|意识|安全|抽检|评估|考核|检查|监测)", r"提高\2\3",
     TYPE_WORDING, SEV_MEDIUM, "「质量」通常与「提高」搭配，不用「增加」。"),
    (r"发扬([^，。；！？、]{0,8})(作用)", r"发挥\1\2",
     TYPE_WORDING, SEV_MEDIUM, "「作用」通常与「发挥」搭配。"),
    # 改善…水平：只限工作类水平；改善人民生活水平是正确搭配，不报
    (r"改善(工作|服务|管理|业务|教学|医疗|执法|生产)(水平)",
     r"提高\1\2", TYPE_WORDING, SEV_MEDIUM,
     "工作类「水平」通常与「提高」搭配；「改善」多接生活、环境、条件等。"),
    # 发挥…作风/传统：作风、优良传统与「发扬」搭配；
    # 发挥工匠精神、发挥传统产业优势是正确搭配，不报
    (r"发挥([^，。；！？、]{0,4}?)(作风)(?!建设|优势)",
     r"发扬\1\2", TYPE_WORDING, SEV_MEDIUM,
     "「作风」通常与「发扬」搭配，不用「发挥」。"),
    (r"发挥(优良|光荣|革命)(传统)", r"发扬\1\2",
     TYPE_WORDING, SEV_MEDIUM, "「优良传统」通常与「发扬」搭配，不用「发挥」。"),
    (r"解决([^，。；！？、]{0,8})(水平|质量)"
     r"(?!问题|不高|不强|不足|不佳|管理|参差|低下|不到位|不齐|不稳|波动)",
     r"提高\1\2",
     TYPE_WORDING, SEV_MEDIUM, "「水平/质量」不能与「解决」搭配。"),
    # 量词搭配
    (r"一(个|名|位)(电脑|机器|设备)", r"一台\2", TYPE_WORDING, SEV_LOW,
     "电脑/机器/设备的量词通常用「台」。"),
    (r"一(个|名|位)(手机|电话)", r"一部\2", TYPE_WORDING, SEV_LOW,
     "手机/电话的量词通常用「部」。"),
    (r"一(个|名|位)(汽车|车辆|轿车)", r"一辆\2", TYPE_WORDING, SEV_LOW,
     "汽车的量词通常用「辆」。"),
    # 百分比写法
    (r"百分之(\d+(?:\.\d+)?)%", r"百分之\1", TYPE_FORMAT, SEV_LOW,
     "「百分之」与「%」重复，保留其一。"),
    (r"百分之([零一二三四五六七八九十百千万点]+)%", r"百分之\1",
     TYPE_FORMAT, SEV_LOW, "「百分之」与「%」重复，保留其一。"),
    # 重复字词
    (r"(的|是|在|和|将)\1|把把(?!关|握)",
     lambda m: m.group(1) or "把", TYPE_GRAMMAR, SEV_MEDIUM,
     "此处字词重复，疑似多打一字。"),
    (r"(我们|你们|他们|进行|开展|通过|根据|按照|关于|对于|已经|可以|"
     r"需要|应该|必须|以及|并且)\1", r"\1", TYPE_GRAMMAR, SEV_MEDIUM,
     "此处词组重复，疑似多打。"),
    # 代词混用（仅提示、需人工确认指代，不自动改）
    (r"(我们|你们|他们|她们)(?!\1)(我们|你们|他们|她们)"
     r"|我我们|你你们|他他们|她她们",
     "", TYPE_GRAMMAR, SEV_MEDIUM,
     "此处两个代词连用、指代不清，疑似多写一个，请确认主语到底是谁。"),
    # 标点：中文后误用英文标点
    (r"(?<=[\u4e00-\u9fff]),", "，", TYPE_PUNCT, SEV_LOW,
     "中文语境应使用全角逗号「，」。"),
    (r"(?<=[\u4e00-\u9fff])\.(?![\d])", "。", TYPE_PUNCT, SEV_LOW,
     "中文语境应使用全角句号「。」。"),
    (r"(?<=[\u4e00-\u9fff])\?", "？", TYPE_PUNCT, SEV_LOW,
     "中文语境应使用全角问号「？」。"),
    (r"(?<=[\u4e00-\u9fff])!", "！", TYPE_PUNCT, SEV_LOW,
     "中文语境应使用全角感叹号「！」。"),
    (r"(?<=[\u4e00-\u9fff]);", "；", TYPE_PUNCT, SEV_LOW,
     "中文语境应使用全角分号「；」。"),
    (r"(?<=[\u4e00-\u9fff]):", "：", TYPE_PUNCT, SEV_LOW,
     "中文语境应使用全角冒号「：」。"),
    (r"\.{3,}", "……", TYPE_PUNCT, SEV_LOW,
     "省略号应为「……」（两个三连点），不用英文句点连写。"),
    (r"。{3,}", "……", TYPE_PUNCT, SEV_LOW,
     "此处疑似省略号，应写「……」。"),
    (r"(?<=[\u4e00-\u9fff])--(?=[\u4e00-\u9fff])", "——", TYPE_PUNCT, SEV_LOW,
     "破折号应为「——」，不用两个连字符。"),
    (r"([，。！？；：、])\1+", r"\1", TYPE_PUNCT, SEV_MEDIUM,
     "标点重复，保留一个即可。"),
    # 空格
    (r"(?<=[\u4e00-\u9fff])[ \u3000]+(?=[\u4e00-\u9fff])", "",
     TYPE_FORMAT, SEV_LOW, "汉字之间不应有空格。"),
    (r"(?<=[A-Za-z]) {2,}(?=[A-Za-z])", " ", TYPE_FORMAT, SEV_LOW,
     "英文单词之间只保留一个空格。"),
]

_COMPILED = [(re.compile(p), repl, t, sev, reason)
             for p, repl, t, sev, reason in _PATTERNS]

# 主语残缺提示（仅提示、不自动改）：通过/经过……，使/让……
_SUBJECTLESS = re.compile(r"(通过|经过|由于)([^。；！？]{2,48})，(使|让|令)")
# 减少了X倍
_REDUCE_TIMES = re.compile(r"减少了?(\d+(?:\.\d+)?)倍")
# 日期
_DATE = re.compile(r"(\d{4})年(\d{1,2})月(\d{1,2})日")


def _issue(para: Paragraph, start: int, end: int, suggestion: str,
           type_: str, severity: str, reason: str) -> Issue:
    return Issue(paragraph_index=para.index, start=start, end=end,
                 original=para.text[start:end], suggestion=suggestion,
                 type=type_, severity=severity, reason=reason,
                 source="规则", location=para.location)


def check_paragraph_rules(para: Paragraph,
                          custom_words: dict[str, str] | None = None) -> list[Issue]:
    text = para.text
    if not text.strip():
        return []
    issues: list[Issue] = []

    # 1) 错别字词表（长词优先，避免短词抢先匹配）
    words = dict(WRONG_WORDS)
    if custom_words:
        words.update(custom_words)
    occupied: list[tuple[int, int]] = []
    for wrong in sorted(words, key=len, reverse=True):
        right = words[wrong]
        start = 0
        while True:
            idx = text.find(wrong, start)
            if idx < 0:
                break
            end = idx + len(wrong)
            if not any(idx < e and end > s for s, e in occupied):
                sev = SEV_LOW if wrong == "其它" else SEV_HIGH
                issues.append(_issue(
                    para, idx, end, right, TYPE_TYPO, sev,
                    f"「{wrong}」为常见错别字写法，应为「{right}」。"))
                occupied.append((idx, end))
            start = idx + 1

    # 2) 模式规则
    for regex, repl, type_, sev, reason in _COMPILED:
        for m in regex.finditer(text):
            suggestion = repl(m) if callable(repl) else (m.expand(repl) if repl else "")
            if suggestion == m.group(0):
                continue
            issues.append(_issue(para, m.start(), m.end(), suggestion,
                                 type_, sev, reason))

    # 3) 主语残缺（提示）
    for m in _SUBJECTLESS.finditer(text):
        issues.append(_issue(
            para, m.start(), m.end(), "", TYPE_GRAMMAR, SEV_MEDIUM,
            "「通过/经过/由于……，使/让……」是常见病句句式，容易造成主语残缺；"
            "建议删去「通过/经过」或删去「使/让」并补出主语，请结合语境判断。"))

    # 4) 减少了X倍
    for m in _REDUCE_TIMES.finditer(text):
        num = float(m.group(1))
        if num > 1:
            frac = f"减少到原来的{1 / num:.4g}" if num != int(num) else \
                f"减少到原来的{int(num)}分之一"
            issues.append(_issue(
                para, m.start(), m.end(), frac, TYPE_WORDING, SEV_MEDIUM,
                "「减少」不能用倍数表示（倍数只用于增加），"
                "应说减少了几分之几或减少到原来的几分之一。"))

    # 5) 不存在的日期
    for m in _DATE.finditer(text):
        year, month, day = (int(m.group(i)) for i in (1, 2, 3))
        if year < 1 or not (1 <= month <= 12) or day < 1 or \
                day > monthrange(year, month)[1]:
            issues.append(_issue(
                para, m.start(), m.end(), "", TYPE_GRAMMAR, SEV_HIGH,
                f"「{m.group(0)}」不是有效日期，请核对年月日。"))

    # 6) 引号/括号/书名号配对
    for left, right, name in [("“", "”", "双引号"), ("（", "）", "圆括号"),
                              ("《", "》", "书名号"), ("【", "】", "方头括号")]:
        if text.count(left) != text.count(right):
            idx = text.find(left) if text.count(left) > text.count(right) \
                else text.find(right)
            if idx >= 0:
                issues.append(_issue(
                    para, idx, idx + 1, "", TYPE_PUNCT, SEV_MEDIUM,
                    f"本段{name}左右数量不一致（左{text.count(left)}个、"
                    f"右{text.count(right)}个），请检查是否漏写或多写。"))

    # 7) 长句提示
    for m in re.finditer(r"[^。！？；\n]+[。！？；]?", text):
        sentence = m.group(0).strip()
        if len(sentence) > 160:
            start = m.start() + (len(m.group(0)) - len(m.group(0).lstrip()))
            issues.append(_issue(
                para, start, start + len(sentence), "", TYPE_GRAMMAR, SEV_LOW,
                f"本句长达{len(sentence)}字，读起来吃力，建议拆成两到三句，"
                "或用分号分层。"))

    # 8) 段末缺标点（正文长段落才提示，标题/列表除外）
    stripped = text.rstrip()
    if (len(stripped) > 30 and "，" in stripped
            and not para.style.lower().startswith(("heading", "title", "toc"))
            and stripped[-1] not in "。！？；：…」』”’）】》.!?;:"):
        issues.append(_issue(
            para, len(stripped) - 1, len(stripped), stripped[-1] + "。",
            TYPE_PUNCT, SEV_LOW, "段落结尾缺少句号。"))

    return issues
