import csv
import ftplib
import hashlib
import json
import urllib.request
import os
import subprocess
import glob
import xml.etree.ElementTree as ET

TR_TEMPLATE = """
<tr>
    <td style="padding: 8px;">DATE</td>
    <td style="padding: 8px;">
        <a href="FILE_NAME" style="font-weight: bold; font-size: 1.05em;">FILE_NAME</a>
    </td>
    <td style="padding: 8px;">FILE_SIZE</td>
    <td style="padding: 8px;">EXE</td>
    <td style="padding: 8px;">SOLVER_VERSIONS</td>
</tr>
"""


def build_offline_installer(version):
    subprocess.run(
        [os.environ.get('ifw_location') + '/bin/binarycreator.exe', '--offline-only',
         '-c', 'prod_v4_src/config/config.xml', '-p', 'prod_v4_src/packages',
         'iRIC_Installer_{}_offline'.format(version)],
        check=True
    )


def update_versions_csv(version, release_date):
    filename = 'iRIC_Installer_{}_offline.exe'.format(version)
    try:
        file_size = os.path.getsize(filename) / 1048576
    except:
        file_size = 123.45
    file_size_str = '{:.2f} MB'.format(file_size)

    with open('versions.csv', 'a', encoding='utf-8') as f:
        f.write('{},{},{}\n'.format(version, release_date, file_size_str))


def make_solver_versions(version):
    solver_xml_path_lst = glob.glob(
        'prod_v4_src/packages/solver.*/meta/package.xml')
    solver_versions_txt = ""
    for xml_file_path in solver_xml_path_lst:
        with open(xml_file_path, 'r', encoding='utf-8') as xml_file:
            tree = ET.parse(xml_file)
            root = tree.getroot()
            solver_version = root.find('Version').text
            solver_name = root.find('DisplayName').text
            solver_versions_txt += f"{solver_name}, version: {solver_version}\n"
            # print(f"Found solver: {solver_name}, version: {solver_version}")
    with open(f"solver_versions_{version}.txt", "w", encoding="utf-8") as f:
        f.write(solver_versions_txt)


def update_index_html():
    versions_html = ''

    with open('versions.csv', 'r', encoding='utf-8') as f:
        reader = csv.reader(f)
        for row in reversed(list(reader)):
            if len(row) == 3:
                filename = 'iRIC_Installer_{}_offline.exe'.format(row[0])
                versions_html += TR_TEMPLATE.replace('DATE', row[1]) \
                    .replace('FILE_NAME', filename) \
                    .replace('FILE_SIZE', row[2]) \
                    .replace('SOLVER_VERSIONS', f"<a href='solver_versions_{row[0]}.txt'>details</a>")

    with open('index_template.html', 'r', encoding='utf-8') as f:
        t = f.read()

    t = t.replace('VERSIONS', versions_html)

    with open('index.html', 'w', encoding='utf-8') as f:
        f.write(t)


def upload_to_ftp(version):
    FTP_HOST = "sv7500.xserver.jp"
    ID = "installer@i-ric.org"
    PASSWORD = os.environ.get('FTP_PASSWORD')

    ftp = ftplib.FTP(FTP_HOST)
    ftp.login(ID, PASSWORD)

    with open('index.html', 'rb') as f:
        ftp.storbinary('STOR index.html', f)

    with open('solver_versions_{}.txt'.format(version), 'rb') as f:
        ftp.storbinary('STOR solver_versions_{}.txt'.format(version), f)

    installer_path = 'iRIC_Installer_{}_offline.exe'.format(version)

    with open(installer_path, 'rb') as f:
        ftp.storbinary('STOR {}'.format(installer_path), f)

    ftp.quit()


# 新サイト（i-ric.org）のオフライン版ページ（/download/offline）への登録（2026-12-09 追加）。
# 旧サーバーの /installer/ は i-ric.org の移行で公開されなくなったため、こちらが公開先になる。
#   環境変数 IRIC_SITE_TOKEN … 新サイトの OFFLINE_INSTALLER_TOKEN と同じ値（必須）
#   環境変数 IRIC_SITE_URL   … 既定は https://i-ric.org
# 手順: 署名付き URL をもらう → 2 ファイルをアップロード → 版を登録（登録した時点でページに出る）
def _site_api(payload):
    base = os.environ.get('IRIC_SITE_URL', 'https://i-ric.org').rstrip('/')
    req = urllib.request.Request(
        base + '/api/offline-installer',
        data=json.dumps(payload).encode('utf-8'),
        headers={'Content-Type': 'application/json',
                 'Authorization': 'Bearer ' + os.environ['IRIC_SITE_TOKEN']},
        method='POST')
    with urllib.request.urlopen(req, timeout=120) as r:
        return json.load(r)


def _sha256(path):
    h = hashlib.sha256()
    with open(path, 'rb') as f:
        for chunk in iter(lambda: f.read(1 << 20), b''):
            h.update(chunk)
    return h.hexdigest()


def upload_to_site(version, release_date):
    uploads = _site_api({'action': 'prepare', 'version': version})['uploads']
    sha = {}
    for u in uploads:
        path = u['name']
        content_type = 'text/plain; charset=utf-8' if path.endswith('.txt') else 'application/octet-stream'
        with open(path, 'rb') as f:
            req = urllib.request.Request(
                u['url'], data=f, method='PUT',
                headers={'Content-Type': content_type,
                         'Content-Length': str(os.path.getsize(path)),
                         'x-upsert': 'true'})
            with urllib.request.urlopen(req, timeout=3600) as r:
                r.read()
        sha[path] = _sha256(path)
        print('  uploaded', path)
    res = _site_api({'action': 'publish', 'version': version,
                     'release_date': release_date, 'sha256': sha})
    print('  published:', res.get('page'))


def main():
    version = os.environ.get('VERSION')
    release_date = os.environ.get('RELEASE_DATE')

    print('Building offline installer')
    build_offline_installer(version)
    print('Updating CSVs')
    update_versions_csv(version, release_date)
    print('Make solver versions')
    make_solver_versions(version)
    print('Make index.html')
    update_index_html()
    print('Uploading to i-ric.org (offline installer page)')
    upload_to_site(version, release_date)
    # 旧サーバー（Xserver）への FTP は控えとして続ける。FTP_PASSWORD が無ければ飛ばす
    if os.environ.get('FTP_PASSWORD'):
        print('Uploading to FTP server (old server, backup)')
        upload_to_ftp(version)


if __name__ == "__main__":
    main()
