"""手工精调表壳圆环参数，并输出校验图叠加在原图上确认。"""
from PIL import Image, ImageDraw

im = Image.open("sam.jpg").convert("RGB")

# 根据上一版校验图的视觉反馈手工微调：
# - 外圆明显偏大且不圆 -> 缩小半径，圆心略右移
# - 内圆偏左下、偏小 -> 增大半径，圆心右移、上移，使内外圆同心
cx, cy = 533.0, 745.0
r_case = 367.0   # 表壳外半径（缩小）
r_dial = 330.0   # 表盘内半径（增大，贴近黑色刻度外沿）

check = im.copy()
cd = ImageDraw.Draw(check)
cd.ellipse([cx - r_case, cy - r_case, cx + r_case, cy + r_case], outline=(255, 0, 0), width=4)
cd.ellipse([cx - r_dial, cy - r_dial, cx + r_dial, cy + r_dial], outline=(0, 255, 0), width=4)

# 表冠框：根据反馈框偏大偏上，缩小并下移
crown_x0, crown_y0, crown_x1, crown_y1 = 896, 700, 944, 790
cd.rectangle([crown_x0, crown_y0, crown_x1, crown_y1], outline=(0, 0, 255), width=4)

check.save("sam_check2.png")
print("已输出第二版校验图: sam_check2.png")
print(f"参数: cx={cx}, cy={cy}, r_case={r_case}, r_dial={r_dial}, crown=({crown_x0},{crown_y0},{crown_x1},{crown_y1})")
