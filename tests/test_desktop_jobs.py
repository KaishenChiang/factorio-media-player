"""Worker lifecycle tests include a real tiny local audio probe."""
import json
import os
from pathlib import Path
import sys
import tempfile
import time
import unittest
from unittest.mock import Mock, patch
import wave

from factorio_av import desktop_jobs as jobs


class DesktopJobsTests(unittest.TestCase):
    def test_request_and_logs_are_durable_and_jobs_have_unique_folders(self):
        with tempfile.TemporaryDirectory() as temporary:
            first=jobs.DesktopJob({'action':'environment'},lambda _:None,jobs_dir=temporary,config={})
            second=jobs.DesktopJob({'action':'environment'},lambda _:None,jobs_dir=temporary,config={})
            self.assertNotEqual(first.folder,second.folder)
            request=json.loads(first.request_path.read_text(encoding='utf-8'))
            self.assertEqual(request['action'],'environment')
            self.assertEqual(request['events_file'],str(first.events_file))
            self.assertEqual(request['cancel_file'],str(first.folder/'cancel.requested'))

    def test_relative_job_root_is_resolved_before_worker_changes_directory(self):
        with tempfile.TemporaryDirectory(dir=Path.cwd()) as temporary:
            relative=Path(temporary).relative_to(Path.cwd())
            job=jobs.DesktopJob({'action':'environment'},lambda _:None,jobs_dir=relative,config={})
            self.assertTrue(job.folder.is_absolute())
            self.assertTrue(job.request_path.is_absolute())
            self.assertTrue(Path(job.request['events_file']).is_absolute())

    def test_cancel_before_process_creation_releases_gui_with_one_terminal_event(self):
        with tempfile.TemporaryDirectory() as temporary:
            events=[]
            job=jobs.DesktopJob({'action':'environment'},events.append,jobs_dir=temporary,config={})
            job.cancel()
            with patch.object(jobs.subprocess,'Popen') as popen:
                job._run()
            popen.assert_not_called()
            self.assertTrue(job.finished.is_set())
            self.assertTrue(Path(job.request['cancel_file']).exists())
            self.assertEqual([event['kind']for event in events],['cancelled'])

    def test_unexpected_process_exit_is_reported(self):
        process=Mock()
        process.poll.return_value=9
        with tempfile.TemporaryDirectory() as temporary,patch.object(jobs.subprocess,'Popen',return_value=process):
            events=[]
            job=jobs.DesktopJob({'action':'environment'},events.append,jobs_dir=temporary,config={})
            job._run()
            self.assertEqual([event['kind']for event in events],['error'])
            self.assertIn('提前退出',events[-1]['message'])

    def test_final_event_written_during_exit_poll_is_drained(self):
        with tempfile.TemporaryDirectory() as temporary:
            events=[]
            job=jobs.DesktopJob({'action':'environment'},events.append,jobs_dir=temporary,config={})
            process=Mock()
            def exited():
                if not job.events_file.exists():
                    job.events_file.write_text(json.dumps(dict(kind='done',message='last event'))+'\n',encoding='utf-8')
                return 0
            process.poll.side_effect=exited
            with patch.object(jobs.subprocess,'Popen',return_value=process):
                job._run()
            self.assertEqual([event['kind']for event in events],['done'])

    def test_partial_utf8_line_is_buffered_until_complete(self):
        with tempfile.TemporaryDirectory() as temporary:
            events=[]
            job=jobs.DesktopJob({'action':'environment'},events.append,jobs_dir=temporary,config={})
            data=(json.dumps(dict(kind='done',message='中文事件'),ensure_ascii=False)+'\n').encode('utf-8')
            split=data.index('中'.encode('utf-8'))+1
            process=Mock();calls=[]
            def popen(*args,**kwargs):
                job.events_file.write_bytes(data[:split])
                return process
            def poll():
                calls.append(1)
                if len(calls)==1:
                    with job.events_file.open('ab')as stream:stream.write(data[split:])
                    return None
                return 0
            process.poll.side_effect=poll
            with patch.object(jobs.subprocess,'Popen',side_effect=popen):
                job._run()
            self.assertEqual([event['kind']for event in events],['done'])
            self.assertEqual(events[0]['message'],'中文事件')

    def test_event_reader_failure_stops_its_worker(self):
        with tempfile.TemporaryDirectory() as temporary:
            events=[]
            job=jobs.DesktopJob({'action':'environment'},events.append,jobs_dir=temporary,config={})
            process=Mock();process.poll.return_value=None
            def popen(*args,**kwargs):
                job.events_file.write_bytes(b'invalid-json\n')
                return process
            with patch.object(jobs.subprocess,'Popen',side_effect=popen), \
                    patch.object(jobs,'stop_process_tree')as stop:
                job._run()
            stop.assert_called_once_with(process)
            self.assertEqual([event['kind']for event in events],['error'])

    def test_real_cancel_stops_worker_and_its_child(self):
        import ctypes
        def alive(pid):
            if os.name=='nt':
                kernel=ctypes.windll.kernel32
                kernel.OpenProcess.restype=ctypes.c_void_p
                handle=kernel.OpenProcess(0x1000,False,pid)
                if not handle:return False
                code=ctypes.c_ulong()
                try:
                    kernel.GetExitCodeProcess(ctypes.c_void_p(handle),ctypes.byref(code))
                    return code.value==259
                finally:kernel.CloseHandle(ctypes.c_void_p(handle))
            try:os.kill(pid,0);return True
            except ProcessLookupError:return False
        with tempfile.TemporaryDirectory() as temporary:
            root=Path(temporary);marker=root/'child.pid';script=root/'wait.py'
            script.write_text("import pathlib,subprocess,sys,time\n"
                "child=subprocess.Popen([sys.executable,'-c','import time;time.sleep(60)'],"
                "creationflags=getattr(subprocess,'CREATE_NO_WINDOW',0))\n"
                f"pathlib.Path({str(marker)!r}).write_text(str(child.pid))\n"
                "time.sleep(60)\n",encoding='utf-8')
            events=[]
            with patch.object(jobs,'worker_command',return_value=[sys.executable,str(script)]):
                job=jobs.DesktopJob({'action':'environment'},events.append,jobs_dir=root/'jobs',config={}).start()
                deadline=time.monotonic()+10
                while not marker.exists()and time.monotonic()<deadline:time.sleep(.05)
                self.assertTrue(marker.exists(),'Test worker did not create its child')
                pid=int(marker.read_text())
                self.assertTrue(alive(pid))
                job.cancel()
                self.assertTrue(job.finished.wait(15),'Cancelled worker did not finish')
                self.assertIsNotNone(job.process.poll())
                self.assertFalse(alive(pid),'Cancelled worker left a child process alive')
                self.assertEqual([event['kind']for event in events if event['kind']in('done','error','cancelled')],['cancelled'])

    def test_stop_ignores_an_already_exited_process(self):
        process=Mock()
        process.poll.return_value=0
        jobs.stop_process_tree(process)
        process.terminate.assert_not_called()
        process.kill.assert_not_called()

    def test_real_configured_python_probe_finishes_without_visible_window(self):
        from factorio_av.media_input import ffmpeg
        try:ffmpeg()
        except ValueError as exc:self.skipTest(str(exc))
        with tempfile.TemporaryDirectory() as temporary:
            root=Path(temporary)
            audio=root/'tiny.wav'
            with wave.open(str(audio),'wb')as output:
                output.setnchannels(2);output.setsampwidth(2);output.setframerate(44100)
                output.writeframes(b'\0'*4410*4)
            events=[]
            job=jobs.DesktopJob({'action':'probe','input_file':str(audio)},events.append,
                                jobs_dir=root/'jobs',config={'python':sys.executable}).start()
            self.assertTrue(job.finished.wait(25),'Local probe process did not finish')
            self.assertEqual(job.process.returncode,0,job.log_file.read_text(encoding='utf-8'))
            terminal=[event for event in events if event['kind']in('done','error','cancelled')]
            self.assertEqual(len(terminal),1,events)
            self.assertEqual(terminal[0]['kind'],'done',events)
            self.assertAlmostEqual(terminal[0]['report']['duration'],.1,places=4)
            self.assertTrue(terminal[0]['report']['audio'])
            self.assertFalse(terminal[0]['report']['video'])


if __name__ == '__main__':
    unittest.main()
