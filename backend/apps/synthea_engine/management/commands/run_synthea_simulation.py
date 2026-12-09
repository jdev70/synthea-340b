import os
import subprocess
from django.core.management.base import BaseCommand
from django.conf import settings

class Command(BaseCommand):
    help = "Run the Synthea simulation engine."

    def add_arguments(self, parser):
        parser.add_argument(
            '--population',
            type=int,
            default=1000,
            help='Number of patients to generate',
        )

    def handle(self, *args, **options):
        population = options['population']
        
        synthea_dir = os.path.join(settings.BASE_DIR, '..', 'synthea')
        bat_script = os.path.join(synthea_dir, 'run_synthea.bat')
        
        if not os.path.exists(bat_script):
            self.stderr.write(self.style.ERROR(f"run_synthea.bat not found at {bat_script}"))  # type: ignore[attr-defined]
            return
            
        self.stdout.write(self.style.SUCCESS(f"Starting Synthea simulation for {population} patients in Grant County, Indiana..."))  # type: ignore[attr-defined]
        
        command = [
            bat_script,
            "Indiana",
            "Grant County",
            "-p", str(population)
        ]
        
        try:
            # Run the batch script and stream output
            process = subprocess.Popen(
                command,
                cwd=synthea_dir,
                stdout=subprocess.PIPE,
                stderr=subprocess.STDOUT,
                text=True,
                bufsize=1
            )
            
            assert process.stdout is not None
            for line in iter(process.stdout.readline, ''):
                self.stdout.write(line.strip())
                
            process.stdout.close()
            return_code = process.wait()
            
            if return_code == 0:
                self.stdout.write(self.style.SUCCESS("Synthea simulation completed successfully!"))  # type: ignore[attr-defined]
            else:
                self.stdout.write(self.style.ERROR(f"Synthea simulation failed with return code {return_code}"))  # type: ignore[attr-defined]
                
        except Exception as e:
            self.stdout.write(self.style.ERROR(f"Error running Synthea: {e}"))  # type: ignore[attr-defined]
