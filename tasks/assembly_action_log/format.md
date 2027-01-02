# Supplied Coding Vocabulary (`actions.json`)

Determine the active recording windows, clock, `record_holds`, and hand rules from the final corrected spoken instructions in `handover.wav`. Notice `"紧固件"` mentioned orally maps to object code `small_attachment`. Use `"null"` (`null` in JSON) only when an object/field is genuinely occluded or unobservable.

## Action Codes (7 valid values for `action`)
| Code | Meaning |
|---|---|
| `pick_up` | 从料盒或桌面取起对象 |
| `put_down` | 放到桌面、放回料盒或归还工具 |
| `transfer` | 手间转交对象（按交接口径记录） |
| `flip` | 明显翻面或改变对象朝向 |
| `adjust` | 对位、调整、摆正或找孔 |
| `fit` | 插入、贴合、压入、就位或装配结合 |
| `fasten` | 手指起扣、手拧或使用工具旋拧紧固 |

## Object Codes (9 valid values for `object`, plus JSON `null` only if unobservable)
- `body`
- `shaft`
- `gear`
- `adapter_plate`
- `bearing_plate`
- `small_attachment`
- `handle`
- `screwdriver`
- `wrench`

> Grouping rule: Merge continuous same-hand, same-action, same-object motions across pauses shorter than `0.8 s` rather than fragmenting minor hand micro-adjustments.
