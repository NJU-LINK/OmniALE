# 结构化问答填写说明

按 [questions.md](questions.md) 观看录像并回答十题。交付 UTF-8 的 `answers.json`。其完整格式见 [answers.schema.json](answers.schema.json)。说明文字可填在各题的 `explanation_zh`，用简体中文交代判断依据、未观察到的情况和不能确认的完成状态。每题 `facts` 中的四条事实全对得 5 分，有误或缺失得 0 分。

每个问题含 `facts` 和 `evidence`。字段或证据确实无法确认时可以省略。事件链与动作顺序按录像所示填写。

## 时间证据

每题时间定位最高 3 分，按该题必要事件的命中比例计算。

一条证据记录一个有关的指导、可见动作或状态。填写 `role`、`modality`、`occurrence`、`start_s`、`end_s`。用 `observation_zh` 简述实际所见或所闻。时间用源录像播放秒数，每行一个起止区间，满足 0 ≤ 起点 < 终点 ≤ 1110.953。同一自然动作的连续步骤可放在同一段，相隔较远的动作或重复出现分别填写。

选择最具体的证据角色。在同一道题内，按同一角色及模态在相关片段中的发生顺序从 1 编号。听到的指导与看到的响应单独记录。比如两条相关工具建议同属 `tool_prompt` 和 `audio`，用不同的出现序号区分。同一次连续响应的子动作可以按响应的角色、模态和同一序号分行填写，各行说明各自观察到的动作。可替换的等价动作只需提交其中一段。单一动作或指导重复使用同一序号时，该组合无法计分。

## 事实字段

填下列字段中的代码、整数或数组。具体代码见下方词表。`action_list` 是动作代码的有序数组。`event_chain` 是按顺序排列的对象列表，每个对象含 `action`、`object`、`state`，分别使用 `action`、`part`、`state` 的代码。口头要求、实际尝试以及确认完成应分别表达。

### Q01

- `prior_pick`（rework_cause_pick）返工所追溯的那次选件
- `neighbor_reminder`（part）附近另一次拿取所对应的确认对象
- `removal_target`（part）指导者要求撤离的已装或未装对象
- `recovery_order`（action_list）返工操作顺序

### Q02

- `readjustment_order`（action_list）从最初调整到再次处理的关键动作顺序
- `later_target`（part）再次指导针对的部件
- `crossbar_location`（position）横杆在部件上的位置要求
- `crossbar_relation`（position）两件侧框横杆之间的目标关系

### Q03

- `earlier_stage`（stage）较早要求所属阶段
- `earlier_requirement`（action）较早要求的连接动作
- `later_stage`（stage）后来要求所属阶段
- `later_requirement`（action）后来要求的连接动作
- `held_item`（part）后来要求发出时手中物件
- `put_down_item`（part）之后放下的物件
- `picked_up_item`（part）之后改拿的物件

### Q04

- `frame_problem`（problem）框架处的紧固问题
- `frame_fastener`（part）框架处建议使用的紧固件
- `first_tray_prerequisite`（part）首盘安装时的必要先备部件
- `first_tray_premature_step`（action）首盘处发生得太早的动作
- `tool`（part）紧固工具
- `recovery_item`（part）首盘纠正操作所用的部件
- `recovery_order`（action_list）该纠正的操作顺序

### Q05

- `selected_tray_size`（size）选件要求的尺寸
- `placement_item`（part）放入要求涉及的物件
- `placement_count`（count）放入要求涉及的数量
- `placement_depth`（depth）推入深度要求
- `fasten_first`（part）优先固定的物件

### Q06

- `first_handled_item`（part）第一次提醒前实际处理的物件
- `next_handled_item`（part）再次提醒前实际处理的物件
- `movement_target`（part）姿态提醒的操作对象
- `support_position`（position）补充指导要求的接触面

### Q07

- `relationship`（relation）两次安装实例的时间及归属关系
- `shared_prerequisite`（part）共同问题涉及的先备部件
- `shared_premature_step`（action）两处发生得太早的动作
- `first_recovery_item`（part）前一实例的纠正部件
- `first_recovery_order`（action_list）前一实例的纠正操作顺序
- `later_trial_relationship`（relation）后一实例中相邻动作之间的关系

### Q08

- `event_chain`（event_chain）中断与恢复期间的可见操作链，逐动作按顺序填写。

### Q09

- `tool_already_used`（part）追加提醒前已实际使用的工具
- `previous_tool_action`（action）追加提醒前已完成的工具动作
- `required_tool`（part）追加要求涉及的工具
- `required_count`（count）追加要求指定的工具数量
- `later_selected_tool`（part）追加要求后实际拿取的工具
- `later_pick`（action）追加要求后的取件动作
- `later_placement`（action）新取工具的后续操作

### Q10

- `placement_item`（part）前次要求放入的物件
- `placement_count`（count）前次要求放入的数量
- `placement_depth`（depth）补充要求的放入深度
- `held_item`（part）重复提醒时手中物件
- `switched_to`（part）之后改拿的物件
- `response_order`（action_list）改拿后所见操作顺序

## 词表

- `rework_cause_pick` `earlier_pick` 相关的较早一次拿取、`neighbor_pick` 紧邻提醒的另一次拿取、`other` 其他。
- `part` `tray` 托盘、`current_installed_tray` 当前已安装托盘、`uninstalled_tray` 尚未安装的托盘、`bottom_tray` 底层托盘、`middle_tray` 中层托盘、`top_tray` 顶层托盘、`side_frame` 侧框、`half_frame` 半框、`upper_half_frame` 手中上方半框、`lower_half_frame` 手中下方半框、`base_frame` 底框、`frame` 整个架体、`crossbar` 横杆、`bracket` 支架、`screw` 螺丝、`small_screw` 小螺丝、`large_screw` 大螺丝、`bolt` 螺栓、`nut` 螺母、`wheel` 脚轮、`wrench` 扳手、`already_used_wrench` 先前已使用的扳手、`another_wrench` 另一把扳手、`table` 桌面、`other` 其他。
- `action` `pick` 拿取、`retrieve` 拿回、`put_down` 放下、`rotate` 翻转或转动、`align` 对齐、`insert` 插入连接处、`place` 放入或放置、`install` 安装、`remove` 拆除、`loosen` 松开连接、`tighten` 紧固、`connect` 开始连接、`defer_connection` 暂缓连接、`disassemble` 拆开部件、`check` 检查或确认、`drop` 掉落、`hold` 握持、`move` 移动、`pause` 暂停、`other` 其他。
- `position` `at_end` 位于部件端部、`at_center` 位于部件中部、`opposite_vertical` 一上一下、`both_up` 均在上方、`both_down` 均在下方、`same_vertical` 在同一上下位置、`left_right` 左右排列、`long_side_on_table` 长侧面着桌、`short_side_on_table` 短侧面着桌、`upright` 直立、`other` 其他。
- `stage` `base_preassembly` 底件预组、`side_to_base_connection` 侧部连接底部、`side_frame_assembly` 侧框组装、`tray_fitting` 托盘安装、`wheel_fitting` 脚轮安装、`final_inspection` 完工检查、`other` 其他。
- `problem` `wrong_fastener` 紧固件不适配、`alignment` 未对齐、`wrong_part` 部件不适配、`loose_joint` 连接未紧固、`missing_tool` 缺少工具、`wrong_order` 工序次序错误、`other` 其他。
- `size` `small` 小、`medium` 中等、`large` 大、`other` 其他。
- `depth` `as_deep_as_possible` 尽可能深、`to_bottom` 推到底、`partway` 推至中途、`at_edge` 保持在入口、`other` 其他。
- `relation` `separate_occurrences` 两段独立发生、`same_attempt` 同一轮连续尝试、`one_occurrence_only` 仅出现一次、`unrelated` 两段无关、`other` 其他。
- `state` `observed` 已观察到该动作、`attempted` 仅有尝试证据、`completed` 能确认已完成。
- `modality` `audio` 语音、`video` 画面。
- `role` `pick` 拿取或补取、`selection_prompt` 选件指导或确认、`rework_prompt` 返工指导、`loosen` 松开连接、`remove` 实际拆除、`rotation_prompt` 翻转指导、`rotate` 实际翻转或转动、`adjustment_prompt` 进一步调整部件的指导、`adjust` 连续调整响应、`connection_prompt` 关于何时连接的指导、`relationship_prompt` 部件相对关系提示、`connect` 实际连接或组装、`try_connect` 尝试连接、`hold` 当时手持物的画面、`change_part` 放下旧件后改拿新件、`insert` 插入连接处、`fastener_prompt` 紧固件选择指导、`approach` 接近紧固部位、`tool_prompt` 工具要求、`use_tool` 取用工具后的连续操作、`corrective_install` 后续补装动作、`try_place` 放入或安装的尝试、`placement_prompt` 放入的指导、`place` 实际放入或放置、`depth_prompt` 推入深度指导、`tighten` 实际旋紧或紧固、`fastening_prompt` 固定要求、`local_adjust` 对局部部件的处理、`posture_prompt` 整体姿态提醒、`support_prompt` 接触面或支撑方向提示、`align_insert` 同轮对齐与插入、`drop` 物件掉落、`retrieve` 掉落或中断后拿回、`try_install` 安装尝试、`tool_response` 补取并放入工具的连续响应、`part_response` 改拿并放入部件的连续响应、`other` 其他证据角色。

## 格式示例

下例仅演示字段与数字写法，时间、部件和答案均为虚构。

```json
{
  "schema_version": "1.0",
  "questions": {
    "Q09": {
      "facts": {"required_tool": "other", "required_count": 3},
      "evidence": [
        {
          "role": "tool_prompt",
          "modality": "audio",
          "occurrence": 1,
          "start_s": 10.1,
          "end_s": 12.8,
          "observation_zh": "指导者说明工具要求。"
        }
      ]
    }
  }
}
```
