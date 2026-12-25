# 绘图所需的数据类型
from datetime import datetime, timedelta

from pydantic import BaseModel, Field, field_validator

from src.sekai.base.timezone import TimeZoneRequest, localize_datetime, parse_datetime_utc
from src.sekai.honor.model import HonorRequest
from src.sekai.profile.model import CardFullThumbnailRequest, PlayerFramePaths

# ``layout`` of the player-centred pages (query, check room). The raw key decides; an absent or
# unknown value draws the classic text layout, so a caller that never sends it renders as before.
SK_LAYOUT_RICH = "rich"


class RankPlayerProfile(BaseModel):
    r"""RankPlayerProfile

    排行榜上一名玩家的展示资料（卡头、称号牌、头像框），只在 rich 版式里绘制

    Attributes
    ----------
    leader_image_path : str | None
        队长卡缩略图路径（只有卡面；没有 leader_card 时使用）
    leader_card : CardFullThumbnailRequest | None
        队长卡完整缩略图（与卡牌一览同一结构：边框、属性、星级、等级、突破），优先于 leader_image_path
    honors : list[HonorRequest]
        称号牌（与个人资料页同一结构，最多绘制前 3 个）
    frame_paths : PlayerFramePaths | None
        头像框各部件路径（与个人资料页同一结构，按横版玩家格绘制）
    """

    leader_image_path: str | None = None
    leader_card: CardFullThumbnailRequest | None = None
    honors: list[HonorRequest] = Field(default_factory=list)
    frame_paths: PlayerFramePaths | None = None


class RankInfo(BaseModel):
    r"""RankInfo

    单个排名数据点信息

    Attributes
    ----------
    rank : int
        排名
    name : str
        玩家名称
    score : Optional[int]
        分数
    time : datetime
        记录时间
    average_round : Optional[int]
        平均周回数
    average_pt : Optional[int]
        平均Pt
    latest_pt : Optional[int]
        最新Pt
    speed : Optional[int]
        时速
    min20_times_3_speed : Optional[int]
        20分钟x3时速
    hour_round : Optional[int]
        本小时周回数
    record_start_at : Optional[datetime]
        记录开始时间
    profile : Optional[RankPlayerProfile]
        玩家展示资料（rich 版式使用；缺省时该玩家只绘制名字）
    """

    rank: int
    name: str
    score: int | None = None
    time: datetime
    average_round: int | None = None
    average_pt: int | None = None
    latest_pt: int | None = None
    speed: int | None = None
    min20_times_3_speed: int | None = None
    hour_round: int | None = None
    record_start_at: datetime | None = None
    profile: RankPlayerProfile | None = None

    @field_validator("time", "record_start_at", mode="before")
    @classmethod
    def parse_datetime_fields(cls, value):
        return parse_datetime_utc(value)


class SpeedInfo(BaseModel):
    r"""SpeedInfo

    时速数据点信息

    Attributes
    ----------
    rank : int
        排名
    score : int
        分数
    speed : Optional[int]
        时速
    record_time : datetime
        记录时间
    """

    rank: int
    score: int
    speed: int | None = None
    record_time: datetime

    @field_validator("record_time", mode="before")
    @classmethod
    def parse_datetime_fields(cls, value):
        return parse_datetime_utc(value)


class SklForecastColumn(BaseModel):
    r"""SklForecastColumn

    榜线预测来源列

    Attributes
    ----------
    key : str
        预测来源标识
    name : str
        预测来源显示名
    ranks : list[RankInfo]
        来源对应的排名预测
    forecast_time : datetime | None
        预测时间
    update_time : datetime | None
        获取时间
    """

    key: str
    name: str
    ranks: list[RankInfo]
    forecast_time: datetime | None = None
    update_time: datetime | None = None

    @field_validator("forecast_time", "update_time", mode="before")
    @classmethod
    def parse_datetime_fields(cls, value):
        return parse_datetime_utc(value)


class SklRequest(TimeZoneRequest):
    r"""SklRequest

    绘制活动排名列表图片所必需的数据

    Attributes
    ----------
    id : int
        活动ID
    region : str
        服务器区域
    start_at : int
        活动开始时间戳
    aggregate_at : int
        活动结束时间戳
    name : str
        活动名称
    banner_img_path : str
        活动Banner路径
    wl_cid : Optional[int]
        World Link角色ID
    chara_icon_path : Optional[str]
        角色图标路径
    ranks : list[RankInfo]
        排名列表
    current_ranks : list[RankInfo] | None
        当前榜线（预测模式下优先使用）
    forecast_columns : list[SklForecastColumn] | None
        多来源预测列
    prediction_notice : str | None
        预测说明
    full : bool
        兼容字段；绘图端按请求中的 ranks 展示
    """

    id: int
    region: str
    start_at: int
    aggregate_at: int
    name: str
    banner_img_path: str
    wl_cid: int | None = None
    chara_icon_path: str | None = None
    ranks: list[RankInfo]
    current_ranks: list[RankInfo] | None = None
    forecast_columns: list[SklForecastColumn] | None = None
    prediction_notice: str | None = None
    full: bool = False

    def model_post_init(self, __context, /) -> None:
        super().model_post_init(__context)
        for item in self.ranks:
            item.time = localize_datetime(item.time, self.timezone)
            item.record_start_at = localize_datetime(item.record_start_at, self.timezone)
        for item in self.current_ranks or []:
            item.time = localize_datetime(item.time, self.timezone)
            item.record_start_at = localize_datetime(item.record_start_at, self.timezone)
        for column in self.forecast_columns or []:
            column.forecast_time = localize_datetime(column.forecast_time, self.timezone)
            column.update_time = localize_datetime(column.update_time, self.timezone)
            for item in column.ranks:
                item.time = localize_datetime(item.time, self.timezone)
                item.record_start_at = localize_datetime(item.record_start_at, self.timezone)


class SKRequest(TimeZoneRequest):
    r"""SKRequest

    绘制排名查询结果图片所必需的数据

    Attributes
    ----------
    id : int
        活动ID
    region : str
        服务器区域
    name : str
        活动名称
    aggregate_at : int
        活动结束时间戳
    ranks : list[RankInfo]
        排名数据列表
    wl_chara_icon_path : Optional[str]
        World Link角色图标路径
    chara_icon_path : Optional[str]
        角色图标路径
    prev_ranks : Optional[RankInfo]
        上一名排名数据
    next_ranks : Optional[RankInfo]
        下一名排名数据
    layout : Optional[str]
        版式：``rich`` 按游戏内排行榜逐行绘制玩家；缺省或其他值为经典文字版式
    """

    id: int
    region: str
    name: str
    aggregate_at: int
    ranks: list[RankInfo]
    wl_chara_icon_path: str | None = None
    chara_icon_path: str | None = None
    prev_ranks: RankInfo | None = None
    next_ranks: RankInfo | None = None
    layout: str | None = None

    def model_post_init(self, __context, /) -> None:
        super().model_post_init(__context)
        for item in self.ranks:
            item.time = localize_datetime(item.time, self.timezone)
            item.record_start_at = localize_datetime(item.record_start_at, self.timezone)
        if self.prev_ranks is not None:
            self.prev_ranks.time = localize_datetime(self.prev_ranks.time, self.timezone)
            self.prev_ranks.record_start_at = localize_datetime(self.prev_ranks.record_start_at, self.timezone)
        if self.next_ranks is not None:
            self.next_ranks.time = localize_datetime(self.next_ranks.time, self.timezone)
            self.next_ranks.record_start_at = localize_datetime(self.next_ranks.record_start_at, self.timezone)


class CFRequest(TimeZoneRequest):
    r"""CFRequest

    绘制查房结果图片所必需的数据

    Attributes
    ----------
    eid : int
        活动ID
    event_name : str
        活动名称
    name : str | None
        玩家名称（可选，优先用于正文标题）
    username : str | None
        玩家名称（兼容字段，效果同 name）
    region : str
        服务器区域
    ranks : list[RankInfo]
        排名数据列表
    prev_rank : RankInfo | None
        上一名排名数据
    next_rank : RankInfo | None
        下一名排名数据
    aggregate_at : int
        活动结束时间戳
    update_at : datetime
        数据更新时间
    wl_chara_icon_path : str | None
        World Link角色图标路径
    layout : str | None
        版式：``rich`` 按游戏内排行榜逐行绘制玩家；缺省或其他值为经典文字版式
    """

    eid: int
    event_name: str
    name: str | None = None
    username: str | None = None
    region: str
    ranks: list[RankInfo]
    prev_rank: RankInfo | None = None
    next_rank: RankInfo | None = None
    aggregate_at: int
    update_at: datetime
    wl_chara_icon_path: str | None = None
    layout: str | None = None

    @field_validator("update_at", mode="before")
    @classmethod
    def parse_datetime_fields(cls, value):
        return parse_datetime_utc(value)

    def model_post_init(self, __context, /) -> None:
        super().model_post_init(__context)
        for item in self.ranks:
            item.time = localize_datetime(item.time, self.timezone)
            item.record_start_at = localize_datetime(item.record_start_at, self.timezone)
        if self.prev_rank is not None:
            self.prev_rank.time = localize_datetime(self.prev_rank.time, self.timezone)
            self.prev_rank.record_start_at = localize_datetime(self.prev_rank.record_start_at, self.timezone)
        if self.next_rank is not None:
            self.next_rank.time = localize_datetime(self.next_rank.time, self.timezone)
            self.next_rank.record_start_at = localize_datetime(self.next_rank.record_start_at, self.timezone)
        self.update_at = localize_datetime(self.update_at, self.timezone)


class CSBRequest(TimeZoneRequest):
    r"""CSBRequest

    绘制查水表热力图图片所必需的数据

    Attributes
    ----------
    eid : int
        活动ID
    event_name : str
        活动名称
    region : str
        服务器区域
    ranks : list[RankInfo]
        玩家轨迹数据
    aggregate_at : int
        活动结束时间戳
    update_at : datetime
        数据更新时间
    wl_chara_icon_path : str | None
        World Link角色图标路径
    layout : str | None
        版式：``rich`` 在热力图上方绘制该玩家的排行榜横条和轨迹汇总；缺省或其他值为经典版式
    profile : RankPlayerProfile | None
        该玩家的展示资料（rich 版式使用）
    """

    eid: int
    event_name: str
    region: str
    ranks: list[RankInfo]
    aggregate_at: int
    update_at: datetime
    wl_chara_icon_path: str | None = None
    layout: str | None = None
    profile: RankPlayerProfile | None = None

    @field_validator("update_at", mode="before")
    @classmethod
    def parse_datetime_fields(cls, value):
        return parse_datetime_utc(value)

    def model_post_init(self, __context, /) -> None:
        super().model_post_init(__context)
        for item in self.ranks:
            item.time = localize_datetime(item.time, self.timezone)
            item.record_start_at = localize_datetime(item.record_start_at, self.timezone)
        self.update_at = localize_datetime(self.update_at, self.timezone)


class SpeedRequest(TimeZoneRequest):
    r"""SpeedRequest

    绘制时速分析图片所必需的数据

    Attributes
    ----------
    event_id : int
        活动ID
    region : str
        服务器区域
    event_name : str
        活动名称
    event_start_at : int
        活动开始时间戳
    event_aggregate_at : int
        活动结束时间戳
    ranks : list[SpeedInfo]
        时速数据列表
    is_wl_event : bool
        是否是World Link活动
    request_type : str
        请求类型说明
    period : timedelta
        时速统计周期
    banner_img_path : str | None
        活动Banner路径
    wl_chara_icon_path : str | None
        World Link角色图标路径
    """

    event_id: int
    region: str
    event_name: str
    event_start_at: int
    event_aggregate_at: int
    ranks: list[SpeedInfo]
    is_wl_event: bool
    request_type: str
    period: timedelta
    banner_img_path: str | None = None
    wl_chara_icon_path: str | None = None

    def model_post_init(self, __context, /) -> None:
        super().model_post_init(__context)
        for item in self.ranks:
            item.record_time = localize_datetime(item.record_time, self.timezone)


class PlayerTraceRequest(TimeZoneRequest):
    r"""PlayerTraceRequest

    绘制玩家排名追踪图片所必需的数据

    Attributes
    ----------
    event_id : int
        活动ID
    region : str
        服务器区域
    wl_chara_icon_path : str | None
        World Link角色图标路径
    ranks : list[RankInfo]
        排名历史数据
    ranks2 : list[RankInfo] | None
        对比玩家的排名历史数据（可选）
    compare_rank : int | None
        作为参考线显示的排名档线
    compare_rank_trace : list[RankInfo] | None
        参考档线的分数线历史数据（可选）
    compare_rank_latest : RankInfo | None
        参考档线的最新点（可选）
    compare_rank_line_score : int | None
        在图表中绘制水平参考线的分数（可选）
    layout : str | None
        版式：``rich`` 在图表上方绘制被追踪玩家的排行榜横条；缺省或其他值为经典版式
    profile : RankPlayerProfile | None
        ``ranks`` 对应玩家的展示资料（rich 版式使用）
    profile2 : RankPlayerProfile | None
        ``ranks2`` 对应玩家的展示资料（rich 版式使用）
    """

    event_id: int
    region: str
    wl_chara_icon_path: str | None = None
    ranks: list[RankInfo]
    ranks2: list[RankInfo] | None = None
    compare_rank: int | None = None
    compare_rank_trace: list[RankInfo] | None = None
    compare_rank_latest: RankInfo | None = None
    compare_rank_line_score: int | None = None
    layout: str | None = None
    profile: RankPlayerProfile | None = None
    profile2: RankPlayerProfile | None = None

    def model_post_init(self, __context, /) -> None:
        super().model_post_init(__context)
        for item in self.ranks:
            item.time = localize_datetime(item.time, self.timezone)
            item.record_start_at = localize_datetime(item.record_start_at, self.timezone)
        for item in self.ranks2 or []:
            item.time = localize_datetime(item.time, self.timezone)
            item.record_start_at = localize_datetime(item.record_start_at, self.timezone)
        for item in self.compare_rank_trace or []:
            item.time = localize_datetime(item.time, self.timezone)
            item.record_start_at = localize_datetime(item.record_start_at, self.timezone)
        if self.compare_rank_latest is not None:
            self.compare_rank_latest.time = localize_datetime(self.compare_rank_latest.time, self.timezone)
            self.compare_rank_latest.record_start_at = localize_datetime(
                self.compare_rank_latest.record_start_at,
                self.timezone,
            )


class RankTraceRequest(TimeZoneRequest):
    r"""RankTraceRequest

    绘制排名档位追踪图片所必需的数据

    Attributes
    ----------
    event_id : int
        活动ID
    region : str
        服务器区域
    wl_chara_icon_path : str | None
        World Link角色图标路径
    target_rank : int
        目标排名
    ranks : list[RankInfo]
        排名历史数据
    predict_ranks : RankInfo | None
        预测排名数据
    """

    event_id: int
    region: str
    wl_chara_icon_path: str | None = None
    target_rank: int
    ranks: list[RankInfo]
    predict_ranks: RankInfo | None = None

    def model_post_init(self, __context, /) -> None:
        super().model_post_init(__context)
        for item in self.ranks:
            item.time = localize_datetime(item.time, self.timezone)
            item.record_start_at = localize_datetime(item.record_start_at, self.timezone)
        if self.predict_ranks is not None:
            self.predict_ranks.time = localize_datetime(self.predict_ranks.time, self.timezone)
            self.predict_ranks.record_start_at = localize_datetime(self.predict_ranks.record_start_at, self.timezone)


class TeamInfo(BaseModel):
    r"""TeamInfo

    团队战队伍信息

    Attributes
    ----------
    team_id : int
        队伍ID
    team_name : str
        队伍名称
    win_rate : float
        队伍胜率 (0.0 - 1.0)
    is_recruiting : bool
        是否急募中
    team_cn_name : Optional[str]
        队伍中文名称
    team_icon_path : Optional[str]
        队伍图标路径
    """

    team_id: int
    team_name: str
    win_rate: float
    is_recruiting: bool
    team_cn_name: str | None = None
    team_icon_path: str | None = None


class WinRateRequest(TimeZoneRequest):
    r"""WinRateRequest

    绘制胜率预测图片所必需的数据

    Attributes
    ----------
    event_id : int
        活动ID
    event_name : str
        活动名称
    region : str
        服务器区域
    wl_chara_icon_path : Optional[str]
        World Link角色图标路径
    updated_at : datetime
        预测更新时间
    event_start_at : int
        活动开始时间戳
    event_aggregate_at : int
        活动结束时间戳
    banner_img_path : Optional[str]
        活动Banner路径
    team_info : List[TeamInfo]
        队伍信息列表
    """

    event_id: int
    event_name: str
    region: str
    wl_chara_icon_path: str | None = None
    updated_at: datetime
    event_start_at: int
    event_aggregate_at: int
    banner_img_path: str | None = None
    team_info: list[TeamInfo]

    @field_validator("updated_at", mode="before")
    @classmethod
    def parse_datetime_fields(cls, value):
        return parse_datetime_utc(value)

    def model_post_init(self, __context, /) -> None:
        super().model_post_init(__context)
        self.updated_at = localize_datetime(self.updated_at, self.timezone)
