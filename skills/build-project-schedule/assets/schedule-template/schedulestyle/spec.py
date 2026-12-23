"""`schedule.yml` 的型別、驗證，以及由它推得的週次與狀態。"""

from __future__ import annotations

import datetime as dt
from pathlib import Path
from typing import Literal

import yaml
from pydantic import BaseModel, ConfigDict, Field, ValidationError, model_validator

Status = Literal["未開始", "進行中", "完成", "落後"]
WEEKDAYS = {"mon": 0, "tue": 1, "wed": 2, "thu": 3, "fri": 4}
ONE_WEEK = dt.timedelta(days=7)


class SpecError(ValueError):
    """規格讀不進來或沒通過驗證；訊息一行一個問題。"""


class Model(BaseModel):
    model_config = ConfigDict(extra="forbid", populate_by_name=True, str_strip_whitespace=True)


class Outputs(Model):
    xlsx: str
    markdown: str | None = None


class Milestone(Model):
    id: str = Field(min_length=1)
    title: str = Field(min_length=1)
    stream: str
    date: dt.date
    outcome: str = Field(min_length=1, description="完成後看得到什麼")
    owner: str = ""
    done: bool = False


class Task(Model):
    stream: str = Field(min_length=1)
    title: str = Field(min_length=1)
    owner: str = Field(min_length=1)
    start: dt.date
    end: dt.date


class Holiday(Model):
    title: str
    start: dt.date
    end: dt.date


class Week(Model):
    week: dt.date = Field(description="該週任一天")
    work: list[str] = []
    deliver: str = ""
    needs: str = ""
    status: Status = "未開始"
    note: str = ""


class Decision(Model):
    title: str = Field(min_length=1)
    due: dt.date
    owner: str = Field(min_length=1)
    kind: str = "決策"
    suggestion: str = ""
    impact: str = ""
    result: str = Field("", description="有答覆就填；空白代表待定")


class Schedule(Model):
    title: str = Field(min_length=1)
    as_of: dt.date = Field(alias="as-of", description="狀態的基準日")
    outputs: Outputs
    week_label: Literal["mon", "tue", "wed", "thu", "fri"] = Field("thu", alias="week-label")
    note: str = ""
    decider: str = Field("主管", description="進度總覽列出這個角色的待決事項")
    milestones: list[Milestone] = Field(min_length=1)
    tasks: list[Task] = Field(min_length=1)
    holidays: list[Holiday] = []
    weeks: list[Week] = []
    decisions: list[Decision] = []

    @model_validator(mode="after")
    def consistent(self) -> Schedule:
        problems: list[str] = []
        ids = [m.id for m in self.milestones]
        problems += [f"里程碑 id 重複：{i}" for i in sorted({i for i in ids if ids.count(i) > 1})]
        streams = {t.stream for t in self.tasks}
        problems += [
            f"里程碑 {m.id} 的 stream「{m.stream}」沒有任何工作使用" for m in self.milestones if m.stream not in streams
        ]
        for before, after in zip(self.milestones, self.milestones[1:], strict=False):
            if after.date < before.date:
                problems.append(f"里程碑要依日期排列：{after.id} 早於 {before.id}")
        for item in (*self.tasks, *self.holidays):
            if item.end < item.start:
                problems.append(f"「{item.title}」的結束日 {item.end} 早於開始日 {item.start}")
        seen: set[dt.date] = set()
        mondays = set(self.mondays())
        for w in self.weeks:
            key = monday(w.week)
            if key in seen:
                problems.append(f"weeks 有兩筆落在同一週：{w.week}")
            if key not in mondays:
                problems.append(f"weeks 的 {w.week} 在所有工作與里程碑的期間之外")
            seen.add(key)
        if problems:
            raise ValueError("\n".join(problems))
        return self

    # --- 推得的值 ---

    def mondays(self) -> list[dt.date]:
        days = [d for t in self.tasks for d in (t.start, t.end)] + [m.date for m in self.milestones]
        first, last = monday(min(days)), monday(max(days))
        weeks = (first + ONE_WEEK * i for i in range((last - first).days // 7 + 1))
        return [w for w in weeks if self.workdays(w)]

    def workdays(self, week_monday: dt.date) -> list[dt.date]:
        """該週週一到週五裡沒放假的日子。"""
        days = [week_monday + dt.timedelta(days=i) for i in range(5)]
        return [d for d in days if not any(h.start <= d <= h.end for h in self.holidays)]

    def label(self, week_monday: dt.date) -> dt.date:
        """代表該週的日期；碰到假日改用前一個工作日，前面沒有就往後找。"""
        wanted = week_monday + dt.timedelta(days=WEEKDAYS[self.week_label])
        days = self.workdays(week_monday)
        return max((d for d in days if d <= wanted), default=min(days, default=wanted))

    def stamp(self) -> str:
        """各工作表標題下的版本列。"""
        return f"{self.as_of} 版。{self.note}" if self.note else f"{self.as_of} 版"

    def week_of(self, week_monday: dt.date) -> Week:
        for w in self.weeks:
            if monday(w.week) == week_monday:
                return w
        return Week(week=self.label(week_monday))

    def streams(self) -> list[str]:
        return list(dict.fromkeys(t.stream for t in self.tasks))

    def base_status(self, index: int) -> str:
        """第 `index` 個里程碑不看今天日期時的狀態：完成、落後、進行中或未開始。"""
        milestone = self.milestones[index]
        if milestone.done:
            return "完成"
        after = monday(self.milestones[index - 1].date) if index else dt.date.min
        states = {w.status for w in self.weeks if after < monday(w.week) <= monday(milestone.date)}
        if "落後" in states:
            return "落後"
        return "進行中" if states & {"進行中", "完成"} else "未開始"

    def status(self, index: int) -> str:
        """基準日 `as_of` 當天的里程碑狀態。"""
        milestone = self.milestones[index]
        if not milestone.done and milestone.date < self.as_of:
            return "逾期"
        return self.base_status(index)

    def pending(self) -> list[Decision]:
        return [d for d in self.decisions if d.owner == self.decider and not d.result]

    def reminders(self) -> list[str]:
        """不擋建置、但更新時程時該處理的事。"""
        out = [
            f"{self.label(monday(w.week)):%m/%d} 那週已過，狀態仍是「{w.status}」"
            for w in self.weeks
            if monday(w.week) + ONE_WEEK <= self.as_of and w.status in ("未開始", "進行中")
        ]
        out += [f"待定案「{d.title}」過了期限 {d.due}" for d in self.decisions if not d.result and d.due < self.as_of]
        out += [
            f"里程碑 {m.id} 過了日期 {m.date}，尚未標 done"
            for m in self.milestones
            if not m.done and m.date < self.as_of
        ]
        return out


def monday(day: dt.date) -> dt.date:
    return day - dt.timedelta(days=day.weekday())


class _UniqueKeyLoader(yaml.SafeLoader):
    """重複的鍵直接報錯；PyYAML 預設讓後面的默默蓋掉前面的。"""


def _mapping(loader: _UniqueKeyLoader, node: yaml.MappingNode) -> dict:
    keys = [loader.construct_object(k) for k, _ in node.value]
    for key in keys:
        if keys.count(key) > 1:
            raise SpecError(f"第 {node.start_mark.line + 1} 行的區段有重複的鍵：{key}")
    return loader.construct_mapping(node)


_UniqueKeyLoader.add_constructor(yaml.resolver.BaseResolver.DEFAULT_MAPPING_TAG, _mapping)


def load(path: Path) -> Schedule:
    try:
        data = yaml.load(path.read_text(encoding="utf-8"), Loader=_UniqueKeyLoader)
    except (OSError, UnicodeDecodeError, yaml.YAMLError) as e:
        raise SpecError(f"讀不到規格：{e}") from e
    try:
        return Schedule.model_validate(data)
    except ValidationError as e:
        lines = []
        for err in e.errors():
            where = ".".join(str(p) for p in err["loc"])
            message = err["msg"].removeprefix("Value error, ")
            lines.append(f"{where}: {message}" if where else message)
        raise SpecError("\n".join(lines)) from e
