from devpilot.security.risk import CommandRisk, DangerousCommandClassifier


def test_classifier_marks_safe_command() -> None:
    assessment = DangerousCommandClassifier().classify(["python", "--version"])

    assert assessment.risk == CommandRisk.SAFE
    assert not assessment.requires_approval


def test_classifier_marks_package_manager_as_warning() -> None:
    assessment = DangerousCommandClassifier().classify(["npm", "install"])

    assert assessment.risk == CommandRisk.WARNING
    assert "lifecycle scripts" in assessment.reasons[0]


def test_classifier_marks_destructive_commands_as_dangerous() -> None:
    classifier = DangerousCommandClassifier()

    commands = [
        ["docker", "system", "prune"],
        ["git", "reset", "--hard"],
        ["rm", "-rf", "."],
        ["del", "file.txt"],
        ["shutdown", "/s"],
        ["powershell", "-Command", "Remove-Item *"],
    ]

    for command in commands:
        assessment = classifier.classify(command)
        assert assessment.risk == CommandRisk.DANGEROUS
        assert assessment.requires_approval
