# 绘图所需的数据类型
from typing import Any, Literal

from pydantic import BaseModel, Field

from src.sekai.base.asset_key import AssetKey
from src.sekai.base.timezone import TimeZoneRequest
from src.sekai.profile.model import DetailedProfileCardRequest, ProfileCardRequest

# =========================== 数据类的定义 =========================== #


def format_music_level(level: int | None, is_plus: bool = False) -> str:
    if level is None:
        return "-"
    return f"{level}+" if is_plus and level > 0 else str(level)


class MusicMD(BaseModel):
    r"""MusicMD

    歌曲元数据信息

    Attributes
    ----------
    id : int
        歌曲ID
    title : str
        歌曲标题
    composer : str
        作曲家
    lyricist : str
        作词家
    arranger : str
        编曲家
    mv_info : list[str] | None
        MV信息列表
    categories : list[str]
        歌曲分类
    release_at : int
        发布时间戳
    is_full_length : bool
        是否完整版
    """

    id: int
    title: str
    composer: str
    lyricist: str
    arranger: str
    mv_info: list[str] | None = None
    categories: list[str]
    release_at: int
    is_full_length: bool


class DifficultyInfo(BaseModel):
    r"""DifficultyInfo

    歌曲难度信息

    Attributes
    ----------
    level : list[int]
        各难度等级列表
    is_plus : list[bool]
        与等级列表顺序一致，缺省时不显示加号
    note_count : list[int]
        各难度Note数量列表
    has_append : bool
        是否有APPEND难度
    order : list[str] | None
        难度展示顺序
    """

    level: list[int]
    is_plus: list[bool] = Field(default_factory=list)
    note_count: list[int]
    has_append: bool
    order: list[str] | None = None

    def level_text(self, index: int) -> str:
        return format_music_level(self.level[index], index < len(self.is_plus) and self.is_plus[index])


class MusicVocalInfo(BaseModel):
    r"""MusicVocalInfo

    歌曲Vocal信息

    Attributes
    ----------
    vocal_info : dict[str, Any]
        Vocal详细信息，结构如：{"caption": str, "characters": [{"characterName": str}]}
    vocal_assets : dict[str, str]
        Vocal资源路径映射，结构如：{"asset_name": "path/to/asset"}
    """

    vocal_info: dict[str, Any]  # {"caption": str, "characters": [{"characterName": str}]}
    vocal_assets: dict[str, str]  # {"xxx": path}


class LeaderboardInfo(BaseModel):
    r"""LeaderboardInfo

    排行榜单项信息

    Attributes
    ----------
    rank : int
        排名
    diff : str
        难度类型 (easy/normal/hard/expert/master/append)
    value : str
        排行榜数值 (如分数百分比、PT数等)
    """

    rank: int
    diff: str
    value: str


class CustomChartInfo(BaseModel):
    score_id: str
    title: str | None = None
    author: str | None = None
    description: str | None = None
    difficulty: str | None = None
    play_level: int | None = None
    is_plus: bool = False
    note_count: int | None = None
    bpm: str | None = None
    published_at: int | None = None
    preview_start_time_sec: float | None = None
    review_count: int | None = None
    play_count: int | None = None
    full_combo_rate: float | None = None
    tags: list[str] | None = None


class MusicDetailRequest(TimeZoneRequest):
    r"""MusicDetailRequest

    绘制歌曲详情图片所必需的数据

    Attributes
    ----------
    region : str
        服务器区域
    music_info : MusicMD
        歌曲元数据
    bpm : int | None
        BPM信息
    vocal : MusicVocalInfo
        Vocal信息
    alias : list[str] | None
        歌曲别名
    length : str | None
        歌曲时长字符串
    difficulty : DifficultyInfo
        难度信息
    event_id : int | None
        关联活动ID
    cn_name : str | None
        中文名称
    music_jacket_path : str
        歌曲封面路径
    event_banner_path : str | None
        活动Banner路径
    limited_times : list[tuple[int, int]] | None
        限定时间列表，每项为 (开始时间, 结束时间) Unix 毫秒时间戳
    leaderboard_matrix : list[list[LeaderboardInfo | None]] | None
        排行榜矩阵，行为live_type，列为target
    leaderboard_music_num : int | None
        参与排行榜的歌曲总数
    leaderboard_live_types : list[str] | None
        排行榜live_type名称列表
    leaderboard_targets : list[str] | None
        排行榜target名称列表
    title : str | None
        附加标题
    title_style : Any | None
        附加标题样式 (dict 或 TextStyle)
    title_shadow : bool
        是否为附加标题添加阴影
    """

    region: str
    music_info: MusicMD
    bpm: int | None = None
    vocal: MusicVocalInfo
    alias: list[str] | None
    length: str | None = None
    difficulty: DifficultyInfo
    event_id: int | None = None
    cn_name: str | None = None
    music_jacket_path: AssetKey
    event_banner_path: str | None = None
    limited_times: list[tuple[int, int]] | None = None
    leaderboard_matrix: list[list[LeaderboardInfo | None]] | None = None
    leaderboard_music_num: int | None = None
    leaderboard_live_types: dict[str, str] | None = None
    leaderboard_targets: dict[str, str] | None = None
    custom_chart_info: CustomChartInfo | None = None
    title: str | None = None
    title_style: Any | None = None
    title_shadow: bool = False


class MusicBriefList(BaseModel):
    r"""MusicBriefList

    简略歌曲列表项数据

    Attributes
    ----------
    id : int
        歌曲ID
    level : int
        歌曲等级 (定数)
    difficulty : DifficultyInfo | None
        歌曲各难度信息
    music_info : MusicMD | None
        歌曲基础信息
    music_jacket_path : str
        歌曲封面路径
    play_result : str | None
        打歌结果 (ap, fc, clear, not_clear)
    """

    id: int
    level: int
    is_plus: bool = False
    difficulty: DifficultyInfo | None = None
    music_info: MusicMD | None = None
    music_jacket_path: AssetKey
    play_result: str | None = None


class MusicBriefListRequest(TimeZoneRequest):
    r"""MusicBriefListRequest

    绘制简略歌曲列表图片所必需的数据

    Attributes
    ----------
    music_list : list[MusicBriefList]
        歌曲列表
    region : str
        服务器区域
    required_difficulty : str
        要求的难度类型 (easy, normal, hard, expert, master, append)
    profile : ProfileCardRequest | None
        用户信息卡片数据
    title : str | None
        附加标题
    title_style : Any | None
        附加标题样式 (dict 或 TextStyle)
    title_shadow : bool
        是否为附加标题添加阴影
    """

    music_list: list[MusicBriefList]
    region: str
    required_difficulty: str = "master"
    profile: ProfileCardRequest | None = None
    title: str | None = None
    title_style: Any | None = None
    title_shadow: bool = False

    def model_post_init(self, __context, /) -> None:
        super().model_post_init(__context)
        if self.profile is not None:
            self.profile.timezone = self.timezone


class MusicCollectionSummary(BaseModel):
    """Ownership and exchange costs for the distinct songs in this list."""

    owned: int = Field(ge=0)
    total: int = Field(ge=0)
    exchangeable: int = Field(ge=0)
    music_cards: int = Field(ge=0)
    prices_unavailable: bool = False


class MusicListRequest(TimeZoneRequest):
    r"""MusicListRequest

    绘制歌曲查询列表图片所必需的数据

    Attributes
    ----------
    user_results : Dict[int, Any]
        用户打歌结果，key为musicId
    music_list : List[Dict[str, Any]]
        查询到的歌曲列表
    collection : MusicCollectionSummary | None
        小名片下方的持有数量和音乐卡用量，公开列表省略
    jackets_path_list : Dict[int, str]
        封面路径映射
    required_difficulties : str
        查询的难度类型
    profile : DetailedProfileCardRequest | None
        用户个人信息
    play_result_icon_path_map : Optional[Dict[str, str]]
        打歌结果图标路径映射
    title : str | None
        附加标题
    title_style : Any | None
        附加标题样式 (dict 或 TextStyle)
    title_shadow : bool
        是否为附加标题添加阴影
    """

    user_results: dict[
        int, Any
    ]  # {"musicId": int, "musicDifficultyType": str, "musicDifficulty": str, "playResult": str}
    music_list: list[dict[str, Any]]  # is_owned is optional for public lists and older callers.
    collection: MusicCollectionSummary | None = None
    jackets_path_list: dict[int, str]  # {musicId: jacket_path}
    required_difficulties: str
    profile: DetailedProfileCardRequest | None = None
    play_result_icon_path_map: dict[str, str] | None = None
    title: str | None = None
    title_style: Any | None = None
    title_shadow: bool = False

    def model_post_init(self, __context, /) -> None:
        super().model_post_init(__context)
        if self.profile is not None:
            self.profile.timezone = self.timezone


class PlayProgressCount(BaseModel):
    r"""打歌进度计数类

    记录玩家在该定数下的歌曲总数、未通数、已通数、全连数、全P数

    Attributes
    ----------
    level : int
        定数，歌曲等级
    total : int
        记录的歌曲总数
    not_clear : int
        未通歌曲数量
    clear : int
        已通歌曲数量
    fc : int
        全连歌曲数量
    ap : int
        全P歌曲数量
    """

    level: int
    is_plus: bool = False
    total: int = 0
    not_clear: int = 0
    clear: int = 0
    fc: int = 0
    ap: int = 0


class PlayProgressRequest(TimeZoneRequest):
    r"""PlayProgressRequest

    合成打歌进度图片所必须的数据

    Attributes
    ----------
    counts : list[ PlayProgressCount ]
        玩家在每个定数的打歌进度
    difficulty : Literal[ "easy", "normal", "hard", "expert", "master", "append" ]
        指定难度，这里只用来指定颜色
    profile : DetailedProfileCardRequest
        用于获取玩家详细信息的简单卡片控件
    """

    counts: list[PlayProgressCount]
    difficulty: Literal["easy", "normal", "hard", "expert", "master", "append"] = "master"
    profile: ProfileCardRequest

    def model_post_init(self, __context, /) -> None:
        super().model_post_init(__context)
        self.profile.timezone = self.timezone


class MusicComboReward(BaseModel):
    r"""MusicComboRewards

    歌曲连击奖励，某个难度某个等级下的可获得的连击奖励（水晶或碎片）

    Attributes
    ----------
    level : int
        歌曲等级，定数
    reward : int = 0
        剩余可获得的奖励数量(水晶或碎片)
    """

    level: int
    is_plus: bool = False
    reward: int = 0


class DetailMusicRewardsRequest(TimeZoneRequest):
    r"""DetailMusicRewardsRequest

    在有抓包数据的情况下合成歌曲奖励图片所必需的数据

    Attributes
    ----------
    rank_rewards : int
        乐曲评级奖励，还未达成的乐曲评级(S)可获得的水晶奖励总数
    combo_rewards : Dict[ Literal[ 'hard', 'expert', 'master', 'append' ], List[ MusicComboRewards ] ]
        乐曲连击奖励，不同难度下不同等级的歌曲可获得的连击奖励（水晶或碎片）
    profile : DetailedProfileCardRequest
        用于获取玩家详细信息的简单卡片控件
    """

    rank_rewards: int = 0
    combo_rewards: dict[Literal["hard", "expert", "master", "append"], list[MusicComboReward]] = Field(
        default_factory=lambda: {
            "hard": [],
            "expert": [],
            "master": [],
            "append": [],
        }
    )
    profile: ProfileCardRequest
    jewel_icon_path: str | None = None
    shard_icon_path: str | None = None

    def model_post_init(self, __context, /) -> None:
        super().model_post_init(__context)
        self.profile.timezone = self.timezone


class BasicMusicRewardsRequest(TimeZoneRequest):
    r"""BasicMusicRewardsRequest

    在无抓包数据的情况下合成歌曲奖励图片所必需的数据

    Attributes
    ----------
    rank_rewards : str
        乐曲评级奖励，示例：
        8800(110X80首)
    combo_rewards : Dict[ str, str ]
        乐曲连击奖励，不同难度下不同等级的歌曲可获得的连击奖励（水晶或碎片）
        示例：
        ```
        {
            'hard': '11150(50X223首)',
            'expert': '18130(70X259首)',
            'master': '41160(70X588首)',
            'append': '1785(15X119首)'
        }
        ```
    profile : BasicProfile
        用于获取玩家基本信息的简单卡片控件
    """

    rank_rewards: str = "0"
    combo_rewards: dict[str, str] = Field(
        default_factory=lambda: {"hard": "0", "expert": "0", "master": "0", "append": "0"}
    )
    profile: ProfileCardRequest
    jewel_icon_path: str | None = None
    shard_icon_path: str | None = None

    def model_post_init(self, __context, /) -> None:
        super().model_post_init(__context)
        self.profile.timezone = self.timezone
