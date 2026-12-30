"""
Deck 模块数据模型

定义组卡推荐相关的 Pydantic 模型，用于组卡推荐图片的绘制请求。
"""

from pydantic import BaseModel, Field

from src.sekai.base.asset_key import AssetKey
from src.sekai.base.timezone import TimeZoneRequest
from src.sekai.profile.model import CardFullThumbnailRequest, DetailedProfileCardRequest

# ========== 谱面精算 / 微操 ==========

# 一张谱面的微操点通常只有几十个；上限只为挡住异常请求。
CHART_MICRO_POINTS_MAX = 2048
CHART_NOTICE_MAX_LENGTH = 512
# 游戏内分数是 int32；留一倍余量，再大只可能是错误数据。
CHART_SCORE_MAX = 2**32


def _finite(**bounds) -> float:
    """A float field that rejects NaN and infinities (``ge`` / ``le`` bounds are optional)."""
    return Field(allow_inf_nan=False, **bounds)


class DeckChartMicroTiming(BaseModel):
    """微操成功率的假设：帧率和打击误差，或者一个固定成功率（指定后取代前三项）。"""

    fps: float = _finite(gt=0, le=1000)
    hit_sigma_ms: float = _finite(ge=0, le=1000)
    hit_bias_ms: float = _finite(default=0, ge=-1000, le=1000)
    success_rate: float | None = _finite(default=None, ge=0, le=1)


class DeckChartMicroPoint(BaseModel):
    """技能窗口边上的一颗音符：故意早打或晚打 ``aim_ms``，让它在窗口内结算。

    ``note_type`` 是组卡库给出的音符类别键，绘图只按键选中文名；``skill_score`` 是成功时的分数系数增量，
    只用于给微操点排序，不作为分数显示。
    """

    time: float = _finite(ge=0, le=86_400)
    note_type: str = Field(default="", max_length=64)
    critical: bool = False
    skill_index: int = Field(ge=0, le=5)
    aim_ms: float = _finite(ge=-10_000, le=10_000)
    earliest_ms: float = _finite(default=0, ge=-10_000, le=10_000)
    latest_ms: float = _finite(default=0, ge=-10_000, le=10_000)
    success_rate: float = _finite(ge=0, le=1)
    skill_score: float = _finite(default=0, ge=0)


class DeckChartScoring(BaseModel):
    """本次请求的谱面计分方式；只有用户要求谱面精算时才会出现。

    Attributes
    ----------
    exact : bool
        单人 / 挑战 Live 为 True（分数精确到个位）；多人 / 自动 Live 为 False（按谱面算出的估计值）
    room_owner : bool
        多人 Live 微操时用户声明自己是房主
    micro : Optional[DeckChartMicroTiming]
        微操的假设；None 表示没有开微操
    micro_points : Optional[List[DeckChartMicroPoint]]
        这张谱面的微操点；空列表表示没有微操点，None 或缺省表示本图不展示（多歌曲对比）
    notice : Optional[str]
        调用方写好的提示文案（例如这首歌没有可用谱面）
    """

    exact: bool = False
    room_owner: bool = False
    micro: DeckChartMicroTiming | None = None
    micro_points: list[DeckChartMicroPoint] | None = Field(default=None, max_length=CHART_MICRO_POINTS_MAX)
    notice: str | None = Field(default=None, max_length=CHART_NOTICE_MAX_LENGTH)


class DeckChartScore(BaseModel):
    """一个卡组按谱面算出的 Live 分数（全部 PERFECT）。

    Attributes
    ----------
    score : int
        所选技能顺序策略下、不含微操的分数
    score_min / score_max : int
        最差 / 最优技能顺序下的分数
    micro_score : Optional[int]
        计入微操期望收益后的分数
    micro_score_max : Optional[int]
        微操全部成功时的分数；和 micro_score 一起给出，没有 micro_score 时不画
    """

    score: int = Field(ge=0, le=CHART_SCORE_MAX)
    score_min: int = Field(ge=0, le=CHART_SCORE_MAX)
    score_max: int = Field(ge=0, le=CHART_SCORE_MAX)
    micro_score: int | None = Field(default=None, ge=0, le=CHART_SCORE_MAX)
    micro_score_max: int | None = Field(default=None, ge=0, le=CHART_SCORE_MAX)


# ========== 基础数据模型 ==========


class DeckCardData(BaseModel):
    """卡组中的卡牌数据

    Attributes
    ----------
    card_thumbnail : CardFullThumbnailRequest
        卡牌缩略图请求信息
    chara_id : int
        角色ID
    skill_level : str
        技能等级
    is_after_training : bool
        是否为特训后状态
    skill_rate : float
        技能加成率
    event_bonus_rate : float
        活动加成率
    is_before_story : bool
        是否已读前篇剧情
    is_after_story : bool
        是否已读后篇剧情
    has_canvas_bonus : bool
        是否有烤森加成
    """

    card_thumbnail: CardFullThumbnailRequest
    chara_id: int
    skill_level: str
    is_after_training: bool = False
    skill_rate: float
    event_bonus_rate: float
    is_before_story: bool = False
    is_after_story: bool = False
    has_canvas_bonus: bool = False


class DeckData(BaseModel):
    """卡组数据

    Attributes
    ----------
    card_data : List[DeckCardData]
        卡组中的卡牌列表
    music_title : Optional[str]
        compare 模式下该结果对应的歌曲标题
    music_id : Optional[int]
        compare 模式下该结果对应的歌曲ID
    music_diff : Optional[str]
        compare 模式下该结果对应的歌曲难度
    music_cover_path : Optional[str]
        compare 模式下该结果对应的歌曲封面路径
    music_query : Optional[str]
        compare 模式下该结果对应的原始查询文本
    pt : Optional[int]
        活动点数
    event_bonus_rate : Optional[float]
        活动加成率
    score_up : Optional[float]
        分数提升率
    total_power : Optional[int]
        综合力
    challenge_score_delta : Optional[int]
        挑战分数差距
    score : Optional[int]
        分数
    live_score : Optional[int]
        Live分数
    mysekai_event_point : Optional[int]
        烤森活动点数
    support_deck_bonus_rate : Optional[float]
        支援卡组加成率
    multi_live_score_up : Optional[float]
        多人Live分数提升率
    challenge_character_id : Optional[int]
        全角色挑战组卡中该卡组所属的挑战角色ID
    chara_icon_path : Optional[str]
        全角色挑战组卡中该卡组所属角色的头像路径
    chara_name : Optional[str]
        全角色挑战组卡中该卡组所属角色的名字
    chart_score : Optional[DeckChartScore]
        该卡组按谱面算出的 Live 分数；None 表示这个卡组（或 compare 模式下这首歌）仍按原方式估算
    """

    card_data: list[DeckCardData]
    support_card_data: list[DeckCardData] = Field(
        default_factory=list, description="该结果的 WL 支援卡配置，event_bonus_rate 为逐卡支援加成"
    )
    music_title: str | None = None
    music_id: int | None = None
    music_diff: str | None = None
    music_cover_path: AssetKey | None = None
    music_query: str | None = None
    pt: int | None = None
    event_bonus_rate: float | None = None
    score_up: float | None = None
    total_power: int | None = None
    challenge_score_delta: int | None = None
    score: int | None = None
    live_score: int | None = None
    mysekai_event_point: int | None = None
    support_deck_bonus_rate: float | None = None
    multi_live_score_up: float | None = None
    challenge_character_id: int | None = None
    chara_icon_path: AssetKey | None = None
    chara_name: str | None = None
    chart_score: DeckChartScore | None = None


class DeckPlannerBoostRow(BaseModel):
    boost: int
    point_per_play: int
    plays: int
    energy: int


class DeckPlannerSong(BaseModel):
    music_id: int | None = None
    query: str | None = None
    title: str
    music_cover_path: AssetKey | None = None
    difficulty: str | None = None
    rows: list[DeckPlannerBoostRow]


class DeckPlannerInfo(BaseModel):
    target_point: int
    current_point: int | None = None
    remaining_point: int
    daily_point: int | None = None
    target_source: str | None = None
    songs: list[DeckPlannerSong]
    warnings: list[str] | None = None


class DeckRequest(TimeZoneRequest):
    """组卡推荐绘制请求

    Attributes
    ----------
    region : str
        服务器地区
    profile : DetailedProfileCardRequest
        用户信息
    deck_data : List[DeckData]
        推荐卡组列表
    music_compare : bool
        是否为多歌曲 compare 模式
    event_name : Optional[str]
        活动名称
    music_title : Optional[str]
        歌曲标题
    music_id : Optional[int]
        歌曲ID
    music_diff : Optional[str]
        歌曲难度
    event_banner_path : Optional[str]
        活动横幅路径
    music_cover_path : Optional[str]
        歌曲封面路径
    is_max_deck : bool
        是否为顶配卡组
    recommend_type : str
        推荐类型
    wl_chara_name : Optional[str]
        WL角色名称
    wl_chara_icon_path : Optional[str]
        WL角色图标路径
    event_id : Optional[int]
        活动ID
    live_type : Optional[str]
        Live类型
    live_name : Optional[str]
        Live名称
    chara_icon_path : Optional[str]
        角色图标路径
    chara_name : Optional[str]
        角色名称
    unit_logo_path : Optional[str]
        组合Logo路径
    attr_icon_path : Optional[str]
        属性图标路径
    is_wl : bool
        是否为WL活动
    multi_live_teammate_power : Optional[int]
        队友综合力
    multi_live_teammate_score_up : Optional[float]
        队友分数提升率
    boost : Optional[int]
        使用的体力倍率
    target : Optional[str]
        优化目标
    unit_filter : Optional[str]
        组合筛选
    attr_filter : Optional[str]
        属性筛选
    excluded_cards : Optional[List[int]]
        排除的卡牌ID列表
    multi_live_score_up_lower_bound : Optional[float]
        多人Live分数提升下限
    skill_order_choose_strategy : Optional[str]
        技能顺序选择策略
    skill_reference_choose_strategy : Optional[str]
        BloomFes花前吸取选择策略
    keep_after_training_state : bool
        是否保持特训状态
    model_name : Optional[List]
        算法名称列表
    canvas_thumbnail_path : Optional[str]
        烤森缩略图路径
    fixed_cards_id : Optional[List[int]]
        固定卡牌ID列表
    fixed_characters_id : Optional[List[int]]
        固定角色ID列表
    cost_times : Optional[dict]
        算法耗时
    wait_times : Optional[dict]
        等待时间
    chart_scoring : Optional[DeckChartScoring]
        谱面精算 / 微操的计分方式；None（默认）时图片与没有这个字段时完全一致
    """

    region: str
    profile: DetailedProfileCardRequest
    deck_data: list[DeckData]
    music_compare: bool = False
    event_name: str | None = None
    music_title: str | None = None
    music_id: int | None = None
    music_diff: str | None = None
    event_banner_path: str | None = None
    music_cover_path: AssetKey | None = None
    is_max_deck: bool = False
    recommend_type: str = ""
    wl_chara_name: str | None = None
    wl_chara_icon_path: str | None = None
    event_id: int | None = None
    live_type: str | None = None
    live_name: str | None = None
    auto_score_notice: str | None = None
    chara_icon_path: str | None = None
    chara_name: str | None = None
    unit_logo_path: str | None = None
    attr_icon_path: str | None = None
    is_wl: bool = False
    multi_live_teammate_power: int | None = None
    multi_live_teammate_score_up: float | None = None
    boost: int | None = None
    target: str | None = None
    unit_filter: str | None = None
    attr_filter: str | None = None
    excluded_cards: list[int] | None = None
    multi_live_score_up_lower_bound: float | None = None
    skill_order_choose_strategy: str | None = None
    skill_reference_choose_strategy: str | None = None
    keep_after_training_state: bool = False
    model_name: list | None = None
    canvas_thumbnail_path: str | None = None
    fixed_cards_id: list[int] | None = None
    fixed_characters_id: list[int] | None = None
    cost_times: dict | None = None
    wait_times: dict | None = None
    event_planner: DeckPlannerInfo | None = None
    chart_scoring: DeckChartScoring | None = None

    def model_post_init(self, __context, /) -> None:
        super().model_post_init(__context)
        self.apply_timezone(self.profile)


# 兼容性别名
CardData = DeckCardData
