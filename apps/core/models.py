from django.db import models


class JointAccountHolder(models.Model):
    """Joint account holder details."""

    account_type = models.CharField(max_length=20, help_text='savings/fd/rd/loan')
    account_id = models.IntegerField()
    name = models.CharField(max_length=200)
    address = models.TextField(blank=True)
    city = models.CharField(max_length=100, blank=True)
    phone = models.CharField(max_length=15, blank=True)
    pincode = models.CharField(max_length=10, blank=True)
    signature = models.ImageField(upload_to='joint_holders/signatures/', blank=True)
    sr_no = models.IntegerField(default=1)

    class Meta:
        ordering = ['sr_no']

    def __str__(self):
        return f'{self.name} - {self.account_type}'
