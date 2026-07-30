import os
import subprocess
import sys

def build_exe():
    print("=== link_doctor 빌드 프로세스 시작 ===")
    
    # 1. 의존성 확인 및 자동 설치
    for package in ["PySide6", "pyinstaller"]:
        try:
            __import__(package.lower())
        except ImportError:
            print(f"필요한 패키지 {package}가 설치되어 있지 않습니다. 설치를 시도합니다...")
            subprocess.check_call([sys.executable, "-m", "pip", "install", package])

    # 2. PyInstaller 컴파일 실행
    # --onefile: 단일 exe 파일로 빌드
    # --noconsole: 실행 시 백그라운드 콘솔 창 숨김 (GUI만 노출)
    # --clean: 캐시 삭제 후 청정 빌드
    cmd = [
        sys.executable, "-m", "PyInstaller",
        "--noconfirm",
        "--onefile",
        "--noconsole",
        "--name=link_doctor",
        "--clean",
        "--add-data=app_icon.ico;.",
        "--icon=app_icon.ico",
        "main.py"
    ]

    
    print(f"컴파일 실행: {' '.join(cmd)}")
    try:
        subprocess.check_call(cmd)
        print("\n=== 빌드 완료! ===")
        print("생성된 실행파일: dist/link_doctor.exe")
    except Exception as e:
        print(f"\n빌드 실패: {e}")
        sys.exit(1)

if __name__ == "__main__":
    build_exe()
