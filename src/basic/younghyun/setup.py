from setuptools import setup


package_name = "m0609_workspace"

setup(
    name=package_name,
    version="0.1.0",
    description="M0609 작업 영역 실측 및 사용자 좌표계 등록 도구",
    maintainer="격자 재단 로봇 프로젝트 팀",
    maintainer_email="maintainer@example.com",
    license="Unspecified",
    py_modules=[package_name],
    data_files=[
        ("share/ament_index/resource_index/packages", [f"resource/{package_name}"]),
        (f"share/{package_name}", ["package.xml"]),
    ],
    install_requires=["setuptools"],
    python_requires=">=3.12",
    entry_points={"console_scripts": [f"{package_name} = {package_name}:ros_main"]},
)
