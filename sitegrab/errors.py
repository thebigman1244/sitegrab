class SiteGrabError(Exception):
    """Fatal problem the user has to act on."""


class MissingDependency(SiteGrabError):
    def __init__(self, package: str, purpose: str, hint: str):
        self.package = package
        self.purpose = purpose
        self.hint = hint
        super().__init__(f"{purpose} needs {package}. {hint}")


class ScopeError(SiteGrabError):
    pass


class BudgetExceeded(SiteGrabError):
    pass


class RobotsDenied(SiteGrabError):
    pass
