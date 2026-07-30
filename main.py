import sys
import os
import logging

# main.py가 복사되었거나 타 경로에서 실행될 때를 대비해 gui.py의 예상 경로 탐색 후 sys.path 등록
app_dir = os.path.dirname(os.path.abspath(__file__))
candidate_dirs = [
    app_dir,
    os.path.join(app_dir, "link_doctor"),
    os.path.join(os.path.dirname(app_dir), "link_doctor"),
    os.path.join(os.path.expanduser("~"), "Downloads", "link_doctor")
]

found_dir = None
for d in candidate_dirs:
    if os.path.exists(os.path.join(d, "gui.py")):
        found_dir = d
        break

if found_dir:
    if found_dir not in sys.path:
        sys.path.insert(0, found_dir)
else:
    # 예외로 찾을 수 없을 때 기본 추가
    if app_dir not in sys.path:
        sys.path.insert(0, app_dir)


from PySide6.QtWidgets import QApplication
from gui import MainWindow


def main():
    # 로그 설정
    logging.basicConfig(
        level=logging.INFO,
        format='%(asctime)s - %(levelname)s - %(message)s'
    )
    
    # QApplication 인스턴스 생성 및 메인 윈도우 실행
    app = QApplication(sys.argv)
    
    # 비밀번호 인증 단계 추가 ("4652" 검증)
    from gui import PasswordDialog
    
    pw_dialog = PasswordDialog()
    if pw_dialog.exec() != PasswordDialog.Accepted:
        sys.exit(0)
    
    window = MainWindow()
    window.show()
    
    sys.exit(app.exec())


if __name__ == "__main__":
    main()
